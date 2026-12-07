"""Text cards for the verified-real-story episodes.

The stock-footage path could not deliver Egyptian social imagery, so an episode
is carried by cards: a dark, branded frame with one line of the narration in
large type. Only a handful of general atmosphere clips are used on top of them.
"""
from __future__ import annotations

import glob
import random
import re
import subprocess
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
SCALE = W / 1280.0  # every legacy size below was tuned on a 1280x720 frame
TOP_PAD, BOTTOM_PAD = int(72 * SCALE), int(132 * SCALE)
MAX_W = W - int(200 * SCALE)
MAX_H = H - TOP_PAD - BOTTOM_PAD
WATERMARK = "قصص واقعية"

PALETTES = [
    ((9, 13, 26), (46, 28, 40), (255, 190, 120)),
    ((8, 18, 26), (26, 48, 62), (240, 220, 165)),
    ((16, 12, 18), (58, 26, 30), (255, 165, 105)),
    ((11, 11, 20), (38, 38, 66), (205, 212, 250)),
]

BLOCKED_VISUAL_TERMS = (
    "temple", "pyramid", "hieroglyph", "pharaoh", "sphinx", "monument",
    "ancient", "ruin", "ruins", "museum", "statue", "obelisk", "luxor",
    "karnak", "aswan", "abu simbel", "giza", "tourist", "tourists", "artifact",
    "معبد", "معابد", "هرم", "أهرام", "اهرام", "هيروغليف", "فرعون", "فراعنة",
    "تمثال", "آثار", "اثار", "أثر", "اثري", "سائح", "سياح", "متحف", "أبو الهول",
    "الكرنك", "الأقصر", "اسوان", "أسوان",
)

SAFE_VISUAL_TERMS = (
    "street", "night", "rain", "window", "curtain", "door", "chair", "table",
    "hands", "hand", "paper", "letter", "letters", "documents", "document",
    "city", "lights", "traffic", "trees", "tree", "sky", "clouds", "road",
    "kitchen", "cup", "tea", "coffee", "book", "notebook", "pen", "corridor",
    "stairs", "shadow", "candle", "lamp", "sea", "waves", "desert", "sand",
    "moon", "car", "bus", "train", "balcony", "shelf", "keys", "clock",
    "شارع", "ليل", "مطر", "شباك", "ستارة", "باب", "كرسي", "طربيزة", "إيدين",
    "ورق", "جواب", "مدينة", "نور", "طريق", "مطبخ", "كوباية", "شاي", "قهوة",
    "كتاب", "قلم", "سلم", "ظل", "شمعة", "بحر", "صحراء", "قمر", "عربية", "قطر",
)


def is_blocked_visual(*fields) -> bool:
    """True when any field mentions an antiquity, monument or tourist scene."""
    blob = " ".join(str(f or "") for f in fields).lower()
    return any(term in blob for term in BLOCKED_VISUAL_TERMS)


def is_safe_visual(*fields) -> bool:
    """Allowlist gate: a clip is used only when its own page slug names a plain,
    faceless scene we recognise AND nothing blocked appears anywhere. Pexels
    gives no description, so anything unrecognised is dropped."""
    blob = " ".join(str(f or "") for f in fields).lower()
    if is_blocked_visual(*fields):
        return False
    return any(term in blob for term in SAFE_VISUAL_TERMS)


FONT_URL = ("https://github.com/googlefonts/noto-fonts/raw/main/hinted/ttf/"
            "NotoKufiArabic/NotoKufiArabic-Black.ttf")
FONT_CACHE = Path("fonts/NotoKufiArabic-Black.ttf")


def _font_path() -> str:
    """A bold Arabic face for the cards: system font if present, otherwise
    fetched once from the Noto repo so the render never depends on the runner."""
    for pattern in ("NotoKufiArabic-*Black*.ttf", "NotoKufiArabic-*Bold*.ttf",
                    "*Arabic*Black*.ttf", "*Arabic*Bold*.ttf",
                    "NotoSansArabic*.ttf", "NotoNaskhArabic*.ttf", "Amiri*.ttf"):
        hits = sorted(glob.glob(f"/usr/share/fonts/**/{pattern}", recursive=True))
        if hits:
            return hits[0]
    if FONT_CACHE.exists() and FONT_CACHE.stat().st_size > 50_000:
        return str(FONT_CACHE)
    try:
        FONT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(FONT_URL, FONT_CACHE)
        if FONT_CACHE.stat().st_size > 50_000:
            print(f"تم تنزيل خط الكروت: {FONT_CACHE}")
            return str(FONT_CACHE)
    except Exception as exc:
        print(f"تعذر تنزيل خط الكروت: {exc}")
    try:
        return subprocess.check_output(
            ["fc-match", "-f", "%{file}", ":lang=ar"], text=True
        ).strip()
    except Exception:
        return ""


FONT_PATH = _font_path()

# Noto Kufi Arabic has no Latin letters and no ASCII punctuation at all, so
# every character that would draw as an empty box is swapped or dropped here.
_UNSAFE_GLYPHS = {
    ".": "", "!": "", ",": "،", "?": "؟", ":": "؛", "*": "", "«": "", "»": "",
    "–": " ", "—": " ", "…": " ", '"': " ", "'": " ", "(": " ", ")": " ",
    "e": "", "t": "", "c": "", "a": "", "b": "", "d": "", "f": "", "g": "",
    "h": "", "i": "", "j": "", "k": "", "l": "", "m": "", "n": "", "o": "",
    "p": "", "q": "", "r": "", "s": "", "u": "", "v": "", "w": "", "x": "",
    "y": "", "z": "",
}
_LATIN_WORDS = {"etc": "إي تي سي"}


def _sanitize(text: str) -> str:
    for latin, arabic in _LATIN_WORDS.items():
        text = re.sub(latin, arabic, text, flags=re.IGNORECASE)
    # a dot between two digits is a decimal point, not punctuation: «45.6»
    # must never reach the screen as «456».
    text = re.sub(r"(?<=\d)[.٫](?=\d)", "\u0000", text)
    out = "".join(_UNSAFE_GLYPHS.get(ch, ch) for ch in text)
    out = out.replace("\u0000", ".")
    # the editor's rule: every figure on screen is written in latin digits.
    out = out.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return re.sub(r"\s{2,}", " ", out).strip()


def _shape(text: str) -> str:
    """Return text ready for PIL. libraqm (direction/language) does the work
    when available; otherwise fall back to arabic_reshaper + bidi."""
    try:
        from bidi.algorithm import get_display
        import arabic_reshaper
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


def _draw_text(draw: ImageDraw.ImageDraw, xy, text, font, fill, anchor="mm", **kw) -> None:
    try:
        draw.text(xy, _shape(text), font=font, fill=fill, anchor=anchor,
                  direction="rtl", language="ar", **kw)
    except Exception:
        draw.text(xy, _shape(text), font=font, fill=fill, anchor=anchor, **kw)


# Three moods the story moves through: a warm opening, a cold dark crisis,
# then warmth again at the end. Only the tint changes; the layout never does.
MOODS = (
    ((14, 11, 12), (58, 30, 24), (255, 186, 118)),   # opening: warm
    ((7, 10, 18), (18, 26, 40), (150, 176, 214)),    # crisis: cold and dark
    ((34, 20, 15), (104, 56, 34), (255, 198, 132)),   # ending: warm again
)


def _mood(phase: float):
    """Interpolate the three moods so neighbouring cards shift by a hair."""
    phase = max(0.0, min(1.0, phase))
    if phase <= 0.5:
        a, b, t = MOODS[0], MOODS[1], phase / 0.5
    else:
        a, b, t = MOODS[1], MOODS[2], (phase - 0.5) / 0.5
    return tuple(
        tuple(int(a[i][k] * (1 - t) + b[i][k] * t) for k in range(3))
        for i in range(3)
    )


def _background(seed: int, phase: float = 0.0) -> Image.Image:
    rnd = random.Random(seed)
    top, bottom, glow = _mood(phase)
    im = Image.new("RGB", (W, H), top)
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / max(H - 1, 1)
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    ox, oy = rnd.randint(180, W - 180), rnd.randint(90, 260)
    rad = rnd.randint(140, 210)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for k in range(9, 0, -1):
        rr = rad * k / 2
        ld.ellipse([ox - rr, oy - rr, ox + rr, oy + rr], fill=glow + (14,))
    im = Image.alpha_composite(im.convert("RGBA"), layer.filter(ImageFilter.GaussianBlur(45)))
    vig = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vig)
    vd.ellipse([-W * 0.25, -H * 0.35, W * 1.25, H * 1.35], fill=110)
    vig = vig.filter(ImageFilter.GaussianBlur(120))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(Image.eval(vig, lambda v: 255 - min(255, v + 60)))
    im = Image.alpha_composite(im, dark)

    # film grain: the difference between a designed frame and a black screen
    grain = Image.effect_noise((W, H), 22).convert("L").convert("RGBA")
    grain.putalpha(16)
    im = Image.alpha_composite(im, grain)

    # soft paper texture: a few wide, very faint bands
    tex = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(tex)
    for i in range(9):
        y0 = int(H * (i / 9.0)) + rnd.randint(-30, 30)
        td.rectangle([0, y0, W, y0 + rnd.randint(40, 120)], fill=(255, 255, 255, rnd.randint(3, 7)))
    im = Image.alpha_composite(im, tex.filter(ImageFilter.GaussianBlur(60)))
    return im.convert("RGB")


def _font_at(size: int):
    px = max(8, int(size * SCALE))
    return ImageFont.truetype(FONT_PATH, px) if FONT_PATH else ImageFont.load_default()


_MEASURE_DRAW = ImageDraw.Draw(Image.new("L", (1, 1)))


def _measure(font: ImageFont.FreeTypeFont, text: str, stroke_width: int = 3) -> float:
    """Width of the text as it will actually be drawn.

    font.getlength() measures the logical string, which is narrower than the
    shaped, bidi-ordered glyphs that land on the canvas, so long words ran off
    the frame. textbbox() measures the real drawn box, stroke included.
    """
    try:
        box = _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font, anchor="lt",
                                     stroke_width=stroke_width,
                                     direction="rtl", language="ar")
    except Exception:
        box = _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font, anchor="lt",
                                     stroke_width=stroke_width)
    return box[2] - box[0]


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if _measure(font, trial) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _fit(text: str, sizes, max_w: int = MAX_W, max_h: int = MAX_H,
         spacing: float = 1.45, max_lines: int | None = 3):
    """Largest size whose wrapped block fits the safe area in at most
    max_lines lines. Type gets bigger, the line count never does."""
    for size in sizes:
        font = _font_at(size)
        lines = _wrap(text, font, max_w)
        line_h = int(size * SCALE * spacing)
        widest = max((_measure(font, line) for line in lines), default=0)
        if (len(lines) * line_h <= max_h and widest <= max_w
                and (max_lines is None or len(lines) <= max_lines)):
            return font, lines, line_h
    size = sizes[-1]
    font = _font_at(size)
    lines = _wrap(text, font, max_w)
    line_h = int(size * SCALE * spacing)
    return font, lines[: max(1, max_h // line_h)], line_h


YEAR_RE = re.compile(r"(١[٩٨]\d\d|٢\d\d\d|1[89]\d\d|20\d\d)")
MAX_LINES = 3
SPLIT_SIZE = 46


def _split_once(text: str) -> tuple[str, str]:
    """Cut near the middle, preferring a comma so neither card starts mid-phrase."""
    mid = len(text) // 2
    best = None
    for match in re.finditer(r"[،؛]\s*", text):
        pos = match.end()
        if 0.25 * len(text) <= pos <= 0.78 * len(text):
            if best is None or abs(pos - mid) < abs(best - mid):
                best = pos
    if best:
        return text[:best].strip(" ،"), text[best:].strip()
    words = text.split()
    if len(words) < 2:
        return text, ""
    acc, cut = 0, None
    for word in words[:-1]:
        acc += len(word) + 1
        if cut is None or abs(acc - mid) < abs(cut - mid):
            cut = acc
    return text[:cut].strip(), text[cut:].strip()


def split_for_cards(text: str, max_lines: int = MAX_LINES, size: int = SPLIT_SIZE) -> list[str]:
    """Keep every card at three lines or fewer; a longer sentence becomes two
    cards instead of shrinking the type."""
    font = _font_at(size)
    width = int(W * 0.72)
    if len(_wrap(text, font, width)) <= max_lines:
        return [text]
    left, right = _split_once(text)
    if not right:
        return [text]
    return split_for_cards(left, max_lines, size) + split_for_cards(right, max_lines, size)


def card_style(text: str, index: int, previous: str | None = None) -> str:
    """Pick a layout so consecutive cards never look the same."""
    if YEAR_RE.search(text):
        style = "date"
    elif text.rstrip().endswith("؟"):
        style = "question"
    elif len(text) <= 46:
        style = "short"
    else:
        style = ("sentence", "lowside")[index % 2]
    if style == previous:
        style = "lowside" if style in ("sentence", "short") else "sentence"
    return style


def make_card(text: str, index: int, out_path: str, previous_style: str | None = None,
              phase: float = 0.0) -> str:
    text = _sanitize(text)
    style = card_style(text, index, previous_style)
    im = _background(seed=index * 7919 + 13, phase=phase)
    draw = ImageDraw.Draw(im)
    accent = _mood(phase)[2]

    if style == "date":
        year = YEAR_RE.search(text).group(0)
        rest = _sanitize(text.replace(f"{year}،", " ").replace(f"{year},", " ")
                         .replace(year, " ")).strip(" ،")
        big = _font_at(150)
        cap_font, cap_lines, cap_h = _fit(rest, range(52, 28, -4), max_h=MAX_H - 210,
                                          max_lines=2) if rest else (None, [], 0)
        block_h = 150 + (len(cap_lines) * cap_h + 30 if cap_lines else 0)
        y = TOP_PAD + (MAX_H - block_h) // 2
        _draw_text(draw, (W // 2, y + 75), year, big, accent)
        for i, line in enumerate(cap_lines):
            _draw_text(draw, (W // 2, y + 170 + i * cap_h), line, cap_font, (255, 255, 255))
    elif style == "short":
        font, lines, line_h = _fit(text, range(96, 44, -8), max_w=int(W * 0.86))
        y0 = TOP_PAD + (MAX_H - len(lines) * line_h) // 2 + line_h // 2
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * line_h), line, font, (255, 255, 255),
                       stroke_width=3, stroke_fill=(0, 0, 0))
    elif style == "question":
        font, lines, line_h = _fit(text, range(72, 36, -4), max_w=int(W * 0.84))
        y0 = TOP_PAD + (MAX_H - len(lines) * line_h) // 2 + line_h // 2
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * line_h), line, font, accent,
                       stroke_width=2, stroke_fill=(0, 0, 0))
    elif style == "lowside":
        font, lines, line_h = _fit(text, range(52, 30, -4), max_w=int(W * 0.72))
        y_end = H - BOTTOM_PAD
        y0 = y_end - len(lines) * line_h + line_h // 2
        for i, line in enumerate(lines):
            _draw_text(draw, (W - 96, y0 + i * line_h), line, font, (255, 255, 255), anchor="rm")
        draw.line([(W - 78, y0 - line_h // 2), (W - 78, y_end)], fill=accent, width=4)
    else:
        font, lines, line_h = _fit(text, range(64, 34, -4), max_w=int(W * 0.84))
        y0 = TOP_PAD + (MAX_H - len(lines) * line_h) // 2 + line_h // 2
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * line_h), line, font, (255, 255, 255),
                       stroke_width=2, stroke_fill=(0, 0, 0))

    wm_font = _font_at(34)
    wm_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _draw_text(ImageDraw.Draw(wm_layer), (W - 52, H - 46), WATERMARK, wm_font,
               (255, 255, 255, 235), anchor="rd", stroke_width=2, stroke_fill=(0, 0, 0, 170))
    im = Image.alpha_composite(im.convert("RGBA"), wm_layer).convert("RGB")
    draw = ImageDraw.Draw(im)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, "PNG")
    return out_path


_SENTENCE_SPLIT = re.compile(r"(?<=[.!؟])\s+|\n+")


def card_texts_from_script(story_text: str, max_chars: int = 95) -> list[str]:
    """Turn narration into card-sized lines, keeping the wording verbatim."""
    chunks: list[str] = []
    for raw_line in story_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line == "---":
            continue
        if line.startswith("(") and line.endswith(")"):
            continue
        for piece in _SENTENCE_SPLIT.split(line):
            piece = piece.strip()
            if piece:
                chunks.append(piece)
    cards: list[str] = []
    current = ""
    for chunk in chunks:
        standalone = chunk.endswith("؟") or len(chunk) <= 46
        candidate = f"{current} {chunk}".strip()
        if not current:
            current = chunk
        elif not standalone and len(candidate) <= max_chars:
            current = candidate
        else:
            cards.append(current)
            current = chunk
        if current.endswith("؟"):
            cards.append(current)
            current = ""
    if current:
        cards.append(current)
    return cards


# --- number cards -----------------------------------------------------------
# Design taken from the approved reference: a flat #04080D frame with hard
# edges, a short gold rule above the number, the number filling the width and
# a warm grey label under it. No plate, no blur, no gradient.
BG_COLOR = (4, 8, 13)            # #04080D
GOLD = (201, 162, 39)
NUMBER_COLOR = (250, 246, 235)
LABEL_COLOR = (176, 168, 155)
# Sizes are in 1080p pixels, not the legacy 1280 frame: the reference was
# measured at 1080p and the editor's gap was given in those pixels.
DASH_W, DASH_H = 150, 7
DASH_GAP = 120                   # bottom of the rule -> top of the number
LABEL_GAP = 60                   # bottom of the number -> top of the label
NUMBER_CAP = int(H * 0.30)       # drawn height the figure aims for
NUMBER_MAX_W = int(W * 0.86)
LABEL_CAP = int(NUMBER_CAP * 0.32)


def _font_px(px: int):
    return ImageFont.truetype(FONT_PATH, max(8, int(px))) if FONT_PATH else ImageFont.load_default()


FONT_REGULAR_URL = ("https://github.com/googlefonts/noto-fonts/raw/main/hinted/ttf/"
                    "NotoKufiArabic/NotoKufiArabic-Regular.ttf")
FONT_REGULAR_CACHE = Path("fonts/NotoKufiArabic-Regular.ttf")


def _font_regular_path() -> str:
    """A lighter face for the label, so the weight step between the figure and
    its label is as clear as it is in the reference."""
    for pattern in ("NotoKufiArabic-Regular.ttf", "NotoSansArabic-Regular.ttf",
                    "*Arabic*Regular.ttf"):
        hits = sorted(glob.glob(f"/usr/share/fonts/**/{pattern}", recursive=True))
        if hits:
            return hits[0]
    if FONT_REGULAR_CACHE.exists() and FONT_REGULAR_CACHE.stat().st_size > 50_000:
        return str(FONT_REGULAR_CACHE)
    try:
        FONT_REGULAR_CACHE.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(FONT_REGULAR_URL, FONT_REGULAR_CACHE)
        if FONT_REGULAR_CACHE.stat().st_size > 50_000:
            return str(FONT_REGULAR_CACHE)
    except Exception as exc:
        print(f"تعذر تنزيل خط التسمية: {exc}")
    return FONT_PATH


FONT_LABEL = _font_regular_path()


def _font_label_px(px: int):
    path = FONT_LABEL or FONT_PATH
    return ImageFont.truetype(path, max(8, int(px))) if path else ImageFont.load_default()


def _drawn_box(font, text: str):
    try:
        return _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font, anchor="lt",
                                      direction="rtl", language="ar")
    except Exception:
        return _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font, anchor="lt")


def _fit_cap(text: str, cap: int, max_w: int, make=_font_px, sizes=None):
    """Largest size whose drawn box is no taller than `cap` and no wider than
    `max_w`. Height first, so the figure keeps the reference's weight."""
    sizes = sizes or range(int(cap * 2.2), 40, -6)
    for px in sizes:
        font = make(px)
        box = _drawn_box(font, text)
        h, w = box[3] - box[1], box[2] - box[0]
        if h <= cap and w <= max_w:
            return font, h, w
    font = make(sizes[-1])
    box = _drawn_box(font, text)
    return font, box[3] - box[1], box[2] - box[0]


def _flat_background() -> Image.Image:
    """One flat colour, edge to edge, exactly as the reference: no plate, no
    blur, no gradient."""
    return Image.new("RGB", (W, H), BG_COLOR)


SEG_GAP = int(W * 0.012)
_SEG_SPLIT = re.compile(r"\s+إلى\s+")
# Noto Kufi Arabic has no full stop and no percent sign, so those two are drawn
# from a Latin face on the same baseline instead of landing as empty boxes.
_PUNCT = re.compile(r"([.%])")
FONT_FALLBACK_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
)


def _font_fallback_path() -> str:
    for path in FONT_FALLBACK_CANDIDATES:
        if Path(path).exists():
            return path
    return FONT_PATH


FONT_FALLBACK = _font_fallback_path()


def _font_fb_px(px: int):
    path = FONT_FALLBACK or FONT_PATH
    return ImageFont.truetype(path, max(8, int(px))) if path else ImageFont.load_default()


# No Latin face on the runner means the fallback is the Kufi face itself, which
# has no full stop and no percent sign: use the Arabic forms of both rather than
# drawing empty boxes.
_LATIN_PUNCT_OK = bool(FONT_FALLBACK) and FONT_FALLBACK != FONT_PATH


def _bbox_anchor(font, text: str, anchor_name: str):
    try:
        return _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font,
                                      anchor=anchor_name, direction="rtl",
                                      language="ar")
    except Exception:
        return _MEASURE_DRAW.textbbox((0, 0), _shape(text), font=font,
                                      anchor=anchor_name)


def _head_segments(number: str):
    """Pieces of a figure: a word inside a range is set smaller, and a decimal
    point or percent sign comes from the fallback face."""
    if not number:
        return None
    parts = [p for p in _SEG_SPLIT.split(number) if p.strip()]
    segs = []
    for i, part in enumerate(parts):
        if i:
            segs.append(("إلى", 0.42, "head"))
        for piece in _PUNCT.split(part):
            piece = piece.strip()
            if not piece:
                continue
            if _PUNCT.fullmatch(piece):
                segs.append((piece, 0.88, "punct"))
            else:
                segs.append((piece, 1.0, "head"))
    if len(segs) == 1:
        return None
    return segs


def _fit_segments(segs, cap: int, max_w: int):
    sizes = range(int(cap * 2.2), 40, -6)

    def measure(px):
        fonts = [_font_px(int(px * r)) if kind == "head" else _font_fb_px(int(px * r))
                 for _, r, kind in segs]
        boxes = [_bbox_anchor(f, t, "rs") for f, (t, _, _) in zip(fonts, segs)]
        widths = [-b[0] for b in boxes]
        total = sum(widths) + SEG_GAP * (len(segs) - 1)
        tops = [-b[1] for b in boxes]
        height = max(tops) + max(b[3] for b in boxes)
        return fonts, boxes, widths, tops, total, height

    for px in sizes:
        fonts, boxes, widths, tops, total, height = measure(px)
        if total <= max_w and height <= cap:
            return fonts, boxes, widths, tops, height
    return measure(sizes[-1])[:5]


def _head_rows(number: str, cap: int):
    """One figure, or two figures stacked when the card carries both numbers."""
    numbers = [n.strip() for n in number.split(" / ") if n.strip()] if number else []
    rows = []
    for value in numbers[:2]:
        segs = _head_segments(value) or [(value, 1.0, "head")]
        fonts, boxes, widths, tops, height = _fit_segments(segs, cap, NUMBER_MAX_W)
        rows.append({"text": value, "segs": segs, "fonts": fonts,
                     "widths": widths, "tops": tops, "height": height,
                     "rtl": bool(re.search(r"[\u0621-\u064A]", value))})
    return rows


def _draw_head_rows(draw, rows, cx, y):
    for row in rows:
        baseline = y + max(row["tops"])
        width = sum(row["widths"]) + SEG_GAP * (len(row["segs"]) - 1)
        if row["rtl"]:
            cursor = cx + width // 2
            for font, w, (seg_text, _, _) in zip(row["fonts"], row["widths"], row["segs"]):
                _draw_text(draw, (cursor, baseline), seg_text, font, NUMBER_COLOR, anchor="rs")
                cursor -= w + SEG_GAP
        else:
            cursor = cx - width // 2
            for font, w, (seg_text, _, _) in zip(row["fonts"], row["widths"], row["segs"]):
                _draw_text(draw, (cursor, baseline), seg_text, font, NUMBER_COLOR, anchor="ls")
                cursor += w + SEG_GAP
        y += row["height"] + int(H * 0.02)
    return y


def make_number_card(text: str, index: int, out_path: str, phase: float = 0.0,
                     label_override: str | None = None) -> str:
    """A number card: short gold rule, the figure, and the label under it."""
    number, label = split_number_label(text)
    if label_override is not None:
        label = _sanitize(label_override)
    im = _flat_background()
    draw = ImageDraw.Draw(im)

    rows = _head_rows(number, NUMBER_CAP) if number else []
    head_font = None
    if len(rows) == 2:
        # رقمين على كارت واحد: كل واحد سطر، أصغر عشان يبانوا الاتنين
        rows = _head_rows(number, int(NUMBER_CAP * 0.62))
        head_h = sum(r["height"] for r in rows) + int(H * 0.02)
        head_w = max(sum(r["widths"]) + SEG_GAP * (len(r["segs"]) - 1) for r in rows)
        head_lines = [number]
    elif rows:
        head_h = rows[0]["height"]
        head_w = sum(rows[0]["widths"]) + SEG_GAP * (len(rows[0]["segs"]) - 1)
        head_lines = [number]
    else:
        # a line of words is set smaller than a figure: it has to read as a
        # caption on the frame, not as a poster.
        head_font, head_h, head_w = _fit_cap(label, int(H * 0.20), int(W * 0.82),
                                             sizes=range(int(H * 0.30), 40, -6))
        head_lines, label = [label], ""

    label_font = label_h = label_w = None
    if label:
        label_font, label_h, label_w = _fit_cap(label, LABEL_CAP, int(W * 0.74),
                                                make=_font_label_px)

    block_h = (DASH_H + DASH_GAP + head_h
               + ((LABEL_GAP + label_h) if label else 0))
    top = (H - block_h) // 2
    cx = W // 2

    rule_y = top + DASH_H // 2
    draw.rectangle([cx - DASH_W // 2, rule_y - DASH_H // 2,
                    cx + DASH_W // 2 - 1, rule_y + DASH_H // 2 - 1], fill=GOLD)

    y = top + DASH_H + DASH_GAP
    if rows:
        # a figure is read left to right even on an Arabic card («48.4%» must
        # never come out as «%4.48»); a phrase like «5 إلى 6» keeps Arabic order.
        _draw_head_rows(draw, rows, cx, y)
    else:
        _draw_text(draw, (cx, y + head_h // 2), head_lines[0], head_font, NUMBER_COLOR)

    if label:
        ly = y + head_h + LABEL_GAP
        _draw_text(draw, (cx, ly + label_h // 2), label, label_font, LABEL_COLOR)

    wm_font = _font_at(30)
    _draw_text(draw, (W - int(52 * SCALE), H - int(46 * SCALE)),
               WATERMARK, wm_font, (255, 255, 255, 55), anchor="rd")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, "PNG")
    return out_path


# --- labels -----------------------------------------------------------------
# Every card carries a label. When the editor's card line has none, the label
# is lifted from the narration sentence that carries that number; a number
# with no sentence and no label is dropped rather than shown bare.
_UNITS = ["", "واحد", "اثنين", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة"]
_UNITS_CONSTRUCT = ["", "واحد", "اثنين", "ثلاث", "أربع", "خمس", "ست", "سبع", "ثمان",
                    "تسع"]
_TEENS = ["عشرة", "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر",
          "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر"]
_TENS = ["", "عشرة", "عشرين", "ثلاثين", "أربعين", "خمسين", "ستين", "سبعين", "ثمانين",
         "تسعين"]
_HUNDREDS = ["", "مئة", "مئتين", "ثلاثمئة", "أربعمئة", "خمسمئة", "ستمئة", "سبعمئة",
             "ثمانمئة", "تسعمئة"]
_STOPWORDS = {"في", "من", "على", "إلى", "عن", "مع", "عام", "عامًا", "عاما", "سنة",
              "سنوات", "لتكون", "ليصبح", "أصبح", "أصبحت", "وكان", "كان", "كانت", "حتى",
              "بعد", "قبل", "هو", "هي", "أن", "إن", "وقد", "ثم", "كل", "هذا", "هذه",
              "ذلك", "تلك", "التي", "الذي", "التى", "بعدها", "و", "ظل", "ظلت", "يقارب",
              "تقريبًا", "تقريبا", "نحو", "اللحظة", "يوم", "يومها", "وقتها", "وقت"}


def _ar_words_below_1000(n: int) -> str:
    parts = []
    h, rest = divmod(n, 100)
    if h:
        parts.append(_HUNDREDS[h])
    if rest:
        if rest < 10:
            parts.append(_UNITS_CONSTRUCT[rest])
        elif rest == 10:
            parts.append("عشرة")
        elif rest < 20:
            parts.append(_TEENS[rest - 10])
        else:
            t, u = divmod(rest, 10)
            parts.append(f"{_UNITS[u]} و{_TENS[t]}" if u else _TENS[t])
    return " و".join(parts)


def _ar_number_variants(number: str) -> list[str]:
    """The ways a number in a card line can appear spelled out in the script."""
    digits = number.replace(",", "").replace("،", "").strip()
    if not digits.isdigit() or int(digits) > 9999:
        return []
    n = int(digits)
    forms = set()
    if n < 1000:
        forms.add(_ar_words_below_1000(n))
    else:
        th, rest = divmod(n, 1000)
        head = {1: "ألف", 2: "ألفين", 3: "ثلاثة آلاف", 4: "أربعة آلاف",
                5: "خمسة آلاف", 6: "ستة آلاف", 7: "سبعة آلاف", 8: "ثمانية آلاف",
                9: "تسعة آلاف"}.get(th, "")
        forms.add(f"{head} و{_ar_words_below_1000(rest)}" if rest else head)
        if th == 1:
            forms.add(f"ألف و{_ar_words_below_1000(rest)}" if rest else "ألف")
    forms.discard("")
    return sorted(forms, key=len, reverse=True)


def _narration_only(script_text: str) -> str:
    body = script_text
    if "# النص الكامل" in body:
        body = body.split("# النص الكامل", 1)[1]
    if "# ملاحظات المونتاج" in body:
        body = body.split("# ملاحظات المونتاج", 1)[0]
    return body


def _label_from_script(number: str, script_text: str, words: int = 3) -> str:
    """Take the few words that follow the number in the narration."""
    body = _narration_only(script_text)
    needles = [number] + _ar_number_variants(number)
    needles += [n.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")) for n in needles]
    for needle in needles:
        if not needle:
            continue
        match = re.search(rf"(?<![\w٠-٩0-9]){re.escape(needle)}(?![\w٠-٩0-9])", body)
        if not match:
            continue
        tail = body[match.end():]
        # a full stop right after the figure is the end of its own clause, not
        # the end of the information: skip it and read the next clause.
        tail = re.sub(r"^[^\w\u0621-\u064A]+", " ", tail)
        tail = re.split(r"[.،؛؟!\n]", tail, 1)[0]
        picked = []
        for word in tail.split():
            word = word.strip("«»()[]\"'")
            if not word:
                continue
            if not picked and word in _STOPWORDS:
                continue
            picked.append(word)
            if len(picked) == words:
                break
        if len(picked) >= 2:
            return " ".join(picked)
    return ""


def card_texts_from_notes(script_text: str) -> list[str]:
    """Read the editor's card list from `# ملاحظات المونتاج`.

    Each «…» item is a card. An item may carry its own label after `|`; when it
    does not, the label is lifted from the narration sentence that carries the
    number, and an item that yields no label at all is dropped instead of being
    drawn as a bare figure.
    """
    if "# ملاحظات المونتاج" not in script_text:
        return []
    notes = script_text.split("# ملاحظات المونتاج", 1)[1]
    for line in notes.splitlines():
        if "كروت" not in line:
            continue
        raw = [item.strip() for item in re.findall(r"«([^»]{1,80})»", line)]
        raw = [item for item in raw if item]
        if len(raw) < 2:
            continue
        cards = []
        for item in raw:
            if "|" in item:
                head, label = (part.strip() for part in item.split("|", 1))
                cards.append(f"{head} | {label}" if label else head)
                continue
            number, label = split_number_label(item)
            if label or not number:
                cards.append(item)
                continue
            found = _label_from_script(number, script_text)
            if found:
                print(f"تسمية من السرد لكارت {number}: {found}")
                cards.append(f"{number} | {found}")
            else:
                print(f"كارت من غير تسمية وملقاش جملة في السرد — اتشال: {item}")
        return cards
    return []


_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_LEAD_NUMBER = re.compile(r"^([0-9٠-٩][0-9٠-٩\s,،./–\-%٪]*)\s*(.*)$")


def split_number_label(text: str) -> tuple[str, str]:
    """Split a card item into the number that leads it and the label after it.

    «٩٠ قرشًا» -> ("90", "قرشًا") · «٥–٦ سنوات» -> ("5–6", "سنوات") ·
    «٢٠٢٣ | الأم المثالية الأولى» -> ("2023", "الأم المثالية الأولى") ·
    «الصف الثاني الابتدائي» -> ("", "الصف الثاني الابتدائي").
    """
    explicit = ""
    if "|" in text:
        text, explicit = (part.strip() for part in text.split("|", 1))
    clean = _sanitize(text)
    if " / " in clean:  # كارتين مدمجين: الرقمين هما العنوان
        return clean.strip(), explicit
    match = _LEAD_NUMBER.match(clean)
    if not match:
        return "", explicit or clean
    number = match.group(1).strip(" ،")
    label = explicit or match.group(2).strip(" ،")
    number = number.translate(_AR_DIGITS)
    # _sanitize drops the en dash; a range like «5–6» must not read «5 6».
    number = re.sub(r"^(\d+)\s+(\d+)$", r"\1 إلى \2", number)
    if label in {"%", "٪"}:
        number, label = f"{number}%", ""
    if not _LATIN_PUNCT_OK:
        number = number.replace(".", "٫").replace("%", "٪")
    return number, label




_SENT_SPLIT = re.compile(r"(?<=[.؟!])\s+")
_STEM_SUFFIXES = ("ية", "ات", "ين", "ون", "ها", "هم", "ال", "ة", "ه", "ي", "ا", "و")


def _norm_word(word: str) -> str:
    word = word.strip("،.؛؟!«»()[]\"'ـ ")
    word = word.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    word = word.replace("ى", "ي").replace("ة", "ه")
    return word


def _stem(word: str) -> str:
    word = _norm_word(word)
    if word.startswith("ال") and len(word) > 4:
        word = word[2:]
    for suffix in _STEM_SUFFIXES:
        if len(word) > 4 and word.endswith(suffix):
            word = word[: -len(suffix)]
            break
    return word


def _card_keywords(text: str) -> list[str]:
    number, label = split_number_label(text)
    words = [w for w in re.split(r"[\s،.]+", label) if w]
    keys = []
    for w in words:
        if _norm_word(w) in _STOPWORDS:
            continue
        s = _stem(w)
        if len(s) >= 2:
            keys.append(s)
    return keys


def card_word_positions(card_texts: list[str], script_text: str):
    """Where each card's words are spoken, as a word index into the narration.

    The narration spells its numbers out, so a figure cannot be matched to its
    text. The card's own label is matched instead, sentence by sentence, in the
    order the cards were written: a card never lands before the card above it,
    and cards spoken inside one long sentence step through it together.
    """
    body = _narration_only(script_text)
    sentences = [s for s in _SENT_SPLIT.split(body) if s.strip()]
    offsets, running = [], 0
    for sentence in sentences:
        offsets.append(running)
        running += len(sentence.split())
    total_words = max(running, 1)
    stems = [[_stem(w) for w in s.split()] for s in sentences]

    positions, prev_word, last_sentence = [], -1, 0
    for text in card_texts:
        keys = set(_card_keywords(text))
        found = found_word = None
        if keys:
            for i in range(last_sentence, len(sentences)):
                for j, word in enumerate(stems[i]):
                    if word in keys:
                        found, found_word = i, j
                        break
                if found is not None:
                    break
        if found is None:
            positions.append(min(prev_word + 20, total_words - 1))
            prev_word = positions[-1]
            continue
        if found == last_sentence and prev_word >= offsets[found] + found_word:
            # same sentence as the card above: step a few words past it
            found_word = min(prev_word - offsets[found] + 4,
                             max(len(stems[found]) - 1, 0))
        index = offsets[found] + found_word
        positions.append(index)
        prev_word, last_sentence = index, found
    return positions, total_words


def _pack_timeline(desired, duration, gap, end_limit, first_start):
    placed, prev_end = [], 0.0
    for index, text, want_start in desired:
        want_start = min(want_start, end_limit - duration)
        start = max(want_start, first_start) if not placed else want_start
        if start < prev_end + gap:
            start = prev_end + gap
        if start + duration > end_limit:
            return None
        placed.append({"index": index, "text": text, "start": round(start, 2),
                       "duration": round(duration, 2)})
        prev_end = start + duration
    return placed



def _norm_ar(text: str) -> str:
    text = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", text or "")
    text = re.sub(r"[\u0623\u0625\u0622]", "\u0627", text)
    text = text.replace("\u0649", "\u064A").replace("\u0629", "\u0647")
    return text.strip()


def _words_alike(a: str, b: str) -> bool:
    """ASR mangles Arabic words; compare stems and allow a short prefix."""
    a, b = _norm_ar(a), _norm_ar(b)
    if not a or not b:
        return False
    if a == b:
        return True
    sa, sb = _stem(a), _stem(b)
    if sa and sb and (sa == sb or (len(sa) >= 3 and len(sb) >= 3 and (sa.startswith(sb) or sb.startswith(sa)))):
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 3 and long.startswith(short)


def _spoken_keys(text: str) -> list[str]:
    """The words a card is heard by: its label, plus any word in its figure."""
    number, label = split_number_label(text)
    words = [w for w in re.split(r"[\s،.:/]+", label) if w]
    words += [w for w in re.split(r"[\s،.:/]+", number) if re.search(r"[\u0621-\u064A]", w)]
    keys = []
    for word in words:
        if _norm_word(word) in _STOPWORDS:
            continue
        if len(_norm_ar(word)) >= 3:
            keys.append(word)
    return keys



def script_word_times(script_text: str, word_times: list[dict]) -> list[float]:
    """Time of every word in the written narration, taken from the ASR words.

    The ASR mangles Arabic words, so the two streams are aligned as sequences
    instead of matched word for word; a replaced block borrows the ASR times
    across its own span."""
    import difflib
    script = _narration_only(script_text).split()
    if not script or not word_times:
        return []
    a = [_norm_ar(w) for w in script]
    b = [_norm_ar(w["w"]) for w in word_times]
    times: list[float | None] = [None] * len(script)
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                times[i1 + k] = float(word_times[j1 + k]["start"])
        elif tag == "replace" and j2 > j1:
            span = j2 - j1
            for k in range(i2 - i1):
                j = j1 + min(int(k * span / max(i2 - i1, 1)), span - 1)
                times[i1 + k] = float(word_times[j]["start"])
    last = None
    for i, value in enumerate(times):
        if value is None:
            times[i] = last
        else:
            last = value
    nxt = None
    for i in range(len(times) - 1, -1, -1):
        if times[i] is None:
            times[i] = nxt
        else:
            nxt = times[i]
    return [t if t is not None else 0.0 for t in times]


def _year_of(text: str) -> str:
    match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", text)
    return match.group(1) if match else ""


def card_times_from_words(card_texts: list[str], word_times: list[dict],
                          cursor: int = 0) -> list[float | None]:
    """Where a dated card is spoken: its label word with its year beside it.

    «7 مارس 2018» must not land on the sentence that says «21 مارس 2022», so the
    year has to be heard within a few words of the label."""
    starts = []
    for text in card_texts:
        keys = _spoken_keys(text)
        year = _year_of(text)
        hit = None
        for i in range(cursor, len(word_times)):
            if not any(_words_alike(word_times[i]["w"], key) for key in keys):
                continue
            if year:
                window = " ".join(w["w"] for w in word_times[max(0, i - 5):i + 7])
                if year not in window:
                    continue
            hit = i
            break
        starts.append(float(word_times[hit]["start"]) if hit is not None else None)
        if hit is not None:
            cursor = hit + 1
    return starts


def _merged_card_text(text: str) -> str:
    if " & " not in text:
        return text
    heads, label = [], ""
    for part in text.split(" & "):
        head, part_label = split_number_label(part)
        heads.append(head)
        label = label or part_label
    return " / ".join(heads) + (f" | {label}" if label else "")


MERGE_MARK = "↔"


def _merge_groups(card_texts: list[str]):
    """A card written with a leading "↔" joins the card above it: two numbers,
    one card on screen. Every number still anchors itself in the narration, so
    the merged card lands where its first number is spoken."""
    clean, group = [], []
    for text in card_texts:
        join_previous = text.strip().startswith(MERGE_MARK)
        body = text.replace(MERGE_MARK, "", 1).strip()
        clean.append(body)
        if join_previous and clean[:-1]:
            group.append(group[-1])
        else:
            group.append(len(set(group)))
    return clean, group


def card_timeline(card_texts: list[str], script_text: str, audio_duration: float,
                  first_start: float = 8.0, gap: float = 0.0,
                  min_duration: float = 3.0, max_duration: float = 5.0,
                  footage_min: float = 1.5,
                  word_times: list[dict] | None = None) -> list[dict]:
    """Each card gets a short window where its number is spoken, not a share of
    the whole video. The footage runs between the cards; the window shrinks
    toward `min_duration` only when the narration speaks the next number sooner
    than that, and a card with no room left before the end is dropped."""
    clean, groups = _merge_groups(card_texts)
    merged_texts = {}
    for text, group in zip(clean, groups):
        merged_texts[group] = _merged_card_text(
            f"{merged_texts[group]} & {text}" if group in merged_texts else text)
    positions, total_words = card_word_positions(clean, script_text)
    aligned = script_word_times(script_text, word_times) if word_times else []
    if aligned:
        spoken = [aligned[pos] if pos is not None and pos < len(aligned) else None
                  for pos in positions]
        # الكروت اللي فيها سنة: الكلمة لوحدها مش كفاية، السنة لازم تكون مسموعة جنبها
        dated = [i for i, text in enumerate(clean) if _year_of(text)]
        if dated:
            heard = card_times_from_words([clean[i] for i in dated], word_times)
            for i, when in zip(dated, heard):
                if when is not None:
                    spoken[i] = when
        print(f"✅ توقيت الكروت من الـASR ({len(word_times)} كلمة مسموعة)")
    else:
        spoken = [(pos / total_words) * audio_duration if pos is not None else None
                  for pos in positions]
        print("⚠️ مفيش توقيت كلمات من الـASR — الكروت على تقدير عدد الكلمات")
    desired, seen, missing = [], set(), []
    for group, start_at in zip(groups, spoken):
        if group in seen:
            continue
        seen.add(group)
        text = merged_texts[group]
        if start_at is None:
            missing.append(text)
            continue
        desired.append((group, text, start_at))
    for text in missing:
        print(f"❌ الكارت ملوش رقم مسموع في الصوت — محتاج مراجعة: {text}")
    end_limit = audio_duration - 1.5
    chosen = None
    step = max_duration
    while step >= min_duration - 1e-6:
        chosen = _pack_timeline(desired, step, gap, end_limit, first_start)
        if chosen:
            break
        step -= 0.5
    if not chosen:
        chosen = []
    # بين كل كارت وكارت 1.5 ث صورة على الأقل، وإلا المشاهد بيشوف وميض؛ والكارت
    # اللي مفيش له وقت يتساب متصل باللي بعده.
    for i, item in enumerate(chosen[:-1]):
        nxt = chosen[i + 1]["start"]
        room = nxt - item["start"] - footage_min
        if room >= min_duration:
            item["duration"] = round(min(item["duration"], room), 2)
        else:
            item["duration"] = round(nxt - item["start"], 2)
    covered = sum(item["duration"] for item in chosen)
    print(f"تايم لاين الكروت: {len(chosen)} كارت، مدة الكارت {step:.1f} ث، "
          f"تغطية {covered:.0f} ث ({covered / max(audio_duration, 1) * 100:.0f}% "
          f"من {audio_duration:.0f} ث)")
    if len(chosen) < len(desired):
        lost = [t for _, t, _ in desired if t not in {c["text"] for c in chosen}]
        print(f"كروت ملقيتش لها وقت: {len(lost)} — {', '.join(lost)}")
    return chosen


def build_cards(texts: list[str], out_dir: str = "cards", style: str | None = None) -> list[str]:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    if style == "number":
        paths = []
        total = max(len(texts) - 1, 1)
        for i, text in enumerate(texts):
            paths.append(make_number_card(text, i, f"{out_dir}/card_{i:03d}.png", phase=i / total))
        return paths
    expanded: list[str] = []
    for text in texts:
        clean = _sanitize(text)
        keep_whole = YEAR_RE.search(clean) or len(clean) <= 46
        expanded.extend([text] if keep_whole else split_for_cards(clean))
    paths, previous = [], None
    total = max(len(expanded) - 1, 1)
    for i, text in enumerate(expanded):
        path = make_card(text, i, f"{out_dir}/card_{i:03d}.png", previous, phase=i / total)
        previous = card_style(_sanitize(text), i, None)
        paths.append(path)
    return paths
