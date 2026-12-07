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
    out = "".join(_UNSAFE_GLYPHS.get(ch, ch) for ch in text)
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


def card_texts_from_notes(script_text: str) -> list[str]:
    """Read the editor's card list from `# ملاحظات المونتاج`.

    The list lives on the first notes line that mentions «كروت» and carries
    «…» items. The items are returned in the order they were written, so the
    number stays the star of the card instead of a split narration sentence.
    Returns an empty list when the script carries no card list.
    """
    if "# ملاحظات المونتاج" not in script_text:
        return []
    notes = script_text.split("# ملاحظات المونتاج", 1)[1]
    for line in notes.splitlines():
        if "كروت" not in line:
            continue
        items = [item.strip() for item in re.findall(r"«([^»]{1,80})»", line)]
        items = [item for item in items if item]
        if len(items) >= 2:
            return items
    return []


_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_LEAD_NUMBER = re.compile(r"^([0-9٠-٩][0-9٠-٩\s,،./–\-]*)\s*(.*)$")


def split_number_label(text: str) -> tuple[str, str]:
    """Split a card item into the number that leads it and the label after it.

    «٩٠ قرشًا» -> ("90", "قرشًا") · «٥–٦ سنوات» -> ("5–6", "سنوات") ·
    «الصف الثاني الابتدائي» -> ("", "الصف الثاني الابتدائي").
    """
    clean = _sanitize(text)
    match = _LEAD_NUMBER.match(clean)
    if not match:
        return "", clean
    number = match.group(1).strip(" ،")
    label = match.group(2).strip(" ،")
    number = number.translate(_AR_DIGITS)
    # _sanitize drops the en dash; a range like «5–6» must not read «5 6».
    number = re.sub(r"^(\d+)\s+(\d+)$", r"\1 إلى \2", number)
    return number, label


def make_number_card(text: str, index: int, out_path: str, phase: float = 0.0) -> str:
    """The number is the star: a big latin-digit figure, a thin gold rule above
    it and the label underneath, on a soft dark plate so the footage shows
    through."""
    number, label = split_number_label(text)
    im = _background(seed=index * 7919 + 13, phase=phase)
    accent = _mood(phase)[2]

    if number:
        head_font, head_lines, head_h = _fit(number, range(210, 60, -10),
                                             max_w=int(W * 0.80), max_h=int(H * 0.42),
                                             max_lines=2)
    else:
        head_font, head_lines, head_h = _fit(label, range(92, 30, -4),
                                             max_w=int(W * 0.70), max_h=int(H * 0.34),
                                             max_lines=3)
        label = ""
    tail_font, tail_lines, tail_h = _fit(label, range(84, 30, -4),
                                         max_w=int(W * 0.74), max_h=int(H * 0.20),
                                         max_lines=2) if label else (None, [], 0)

    rule_gap = int(H * 0.045)
    block_h = len(head_lines) * head_h + (rule_gap + len(tail_lines) * tail_h if tail_lines else 0)
    top = TOP_PAD + max((MAX_H - block_h) // 2, 0)

    plate_pad_x, plate_pad_y = int(W * 0.07), int(H * 0.06)
    widest = max([_measure(head_font, line) for line in head_lines] +
                 ([_measure(tail_font, line) for line in tail_lines] if tail_lines else [0]))
    cx, cy = W // 2, top + block_h // 2
    half_w = int(widest / 2) + plate_pad_x
    half_h = block_h // 2 + plate_pad_y
    plate = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(plate).rounded_rectangle(
        [cx - half_w, cy - half_h, cx + half_w, cy + half_h],
        radius=int(H * 0.035), fill=(6, 9, 16, 130))
    plate = plate.filter(ImageFilter.GaussianBlur(int(H * 0.014)))
    im = Image.alpha_composite(im.convert("RGBA"), plate).convert("RGB")
    draw = ImageDraw.Draw(im)

    y = top + head_h // 2
    for line in head_lines:
        _draw_text(draw, (cx, y), line, head_font, (255, 255, 255),
                   stroke_width=max(2, int(3 * SCALE)), stroke_fill=(0, 0, 0))
        y += head_h
    if tail_lines:
        rule_y = top + len(head_lines) * head_h + int(rule_gap * 0.35)
        rule_w = max(int(_measure(head_font, head_lines[-1]) * 0.42), int(W * 0.10))
        draw.line([(cx - rule_w // 2, rule_y), (cx + rule_w // 2, rule_y)],
                  fill=accent, width=max(3, int(5 * SCALE)))
        y = rule_y + int(rule_gap * 0.65) + tail_h // 2
        for line in tail_lines:
            _draw_text(draw, (cx, y), line, tail_font, accent)
            y += tail_h

    wm_font = _font_at(34)
    wm_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _draw_text(ImageDraw.Draw(wm_layer), (W - int(52 * SCALE), H - int(46 * SCALE)),
               WATERMARK, wm_font, (255, 255, 255, 235), anchor="rd",
               stroke_width=2, stroke_fill=(0, 0, 0, 170))
    im = Image.alpha_composite(im.convert("RGBA"), wm_layer).convert("RGB")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, "PNG")
    return out_path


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
