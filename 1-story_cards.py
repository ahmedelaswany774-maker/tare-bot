"""Text cards for the verified-real-story episodes.

The stock-footage path could not deliver Egyptian social imagery, so an episode
is carried by cards: a dark, branded frame with one line of the narration in
large type. Only a handful of general atmosphere clips are used on top of them.
"""
from __future__ import annotations

import glob
import random
import urllib.request
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1280, 720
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


def is_safe_visual(*fields) -> bool:
    """Allowlist gate: a clip is used only when its own page slug names a plain,
    faceless scene we recognise AND nothing blocked appears anywhere. Pexels
    gives no description, so anything unrecognised is dropped."""
    blob = " ".join(str(f or "") for f in fields).lower()
    if is_blocked_visual(*fields):
        return False
    return any(term in blob for term in SAFE_VISUAL_TERMS)


def is_blocked_visual(*fields) -> bool:
    """True when any field mentions an antiquity, monument or tourist scene."""
    blob = " ".join(str(f or "") for f in fields).lower()
    return any(term in blob for term in BLOCKED_VISUAL_TERMS)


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


_UNSAFE_GLYPHS = {".": "", "!": "", ",": "،", "?": "؟"}


def _sanitize(text: str) -> str:
    """Noto Kufi Arabic has no ASCII '.' or '!'; swap or drop them so the card
    never shows a tofu box."""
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


def _background(seed: int, index: int) -> Image.Image:
    rnd = random.Random(seed)
    top, bottom, glow = PALETTES[index % len(PALETTES)]
    im = Image.new("RGB", (W, H), top)
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / max(H - 1, 1)
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    # soft lamp glow
    ox, oy = rnd.randint(180, W - 180), rnd.randint(90, 260)
    rad = rnd.randint(140, 210)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for k in range(9, 0, -1):
        rr = rad * k / 2
        ld.ellipse([ox - rr, oy - rr, ox + rr, oy + rr], fill=glow + (12,))
    im = Image.alpha_composite(im.convert("RGBA"), layer.filter(ImageFilter.GaussianBlur(45)))
    # vignette
    vig = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vig)
    vd.ellipse([-W * 0.25, -H * 0.35, W * 1.25, H * 1.35], fill=110)
    vig = vig.filter(ImageFilter.GaussianBlur(120))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(Image.eval(vig, lambda v: 255 - min(255, v + 60)))
    return Image.alpha_composite(im, dark).convert("RGB")


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if font.getlength(trial) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


YEAR_RE = re.compile(r"(١[٩٨]\d\d|٢\d\d\d|1[89]\d\d|20\d\d)")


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


def make_card(text: str, index: int, out_path: str, previous_style: str | None = None) -> str:
    text = _sanitize(text)
    style = card_style(text, index, previous_style)
    im = _background(seed=index * 7919 + 13, index=index)
    draw = ImageDraw.Draw(im)
    accent = PALETTES[index % len(PALETTES)][2]

    def font_at(size: int):
        return ImageFont.truetype(FONT_PATH, size) if FONT_PATH else ImageFont.load_default()

    if style == "date":
        year = YEAR_RE.search(text).group(0)
        rest = _sanitize(text.replace(f"{year}،", " ").replace(f"{year},", " ")
                         .replace(year, " ")).strip(" ،")
        big = font_at(150)
        _draw_text(draw, (W // 2, H // 2 - 40), year, big, accent)
        if rest:
            small = font_at(46)
            lines = _wrap(rest, small, int(W * 0.8))[:3]
            for i, line in enumerate(lines):
                _draw_text(draw, (W // 2, H // 2 + 110 + i * 62), line, small, (255, 255, 255))
    elif style == "short":
        big = font_at(84)
        lines = _wrap(text, big, int(W * 0.84))[:4]
        y0 = H // 2 - (len(lines) - 1) * 62
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * 124), line, big, (255, 255, 255),
                       stroke_width=3, stroke_fill=(0, 0, 0))
    elif style == "question":
        mid = font_at(64)
        lines = _wrap(text, mid, int(W * 0.8))[:5]
        y0 = H // 2 - (len(lines) - 1) * 48
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * 96), line, mid, accent,
                       stroke_width=2, stroke_fill=(0, 0, 0))
    elif style == "lowside":
        small = font_at(46)
        lines = _wrap(text, small, int(W * 0.62))[:5]
        y0 = int(H * 0.55)
        for i, line in enumerate(lines):
            _draw_text(draw, (W - 90, y0 + i * 66), line, small, (255, 255, 255), anchor="rm")
        draw.line([(W - 90, y0 - 60), (W - 90, y0 + len(lines) * 66 - 20)], fill=accent, width=4)
    else:
        mid = font_at(58 if len(text) <= 100 else 50)
        lines = _wrap(text, mid, int(W * 0.82))[:5]
        y0 = H // 2 - (len(lines) - 1) * 44
        for i, line in enumerate(lines):
            _draw_text(draw, (W // 2, y0 + i * 88), line, mid, (255, 255, 255),
                       stroke_width=2, stroke_fill=(0, 0, 0))

    wm_font = font_at(26)
    _draw_text(draw, (W - 46, H - 42), WATERMARK, wm_font, (255, 255, 255, 150), anchor="rd")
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


def build_cards(texts: list[str], out_dir: str = "cards") -> list[str]:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    paths, previous = [], None
    for i, text in enumerate(texts):
        path = make_card(text, i, f"{out_dir}/card_{i:03d}.png", previous)
        previous = card_style(_sanitize(text), i, None)
        paths.append(path)
    return paths
