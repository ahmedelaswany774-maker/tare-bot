#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ES-035 Taqni Shopping product cards v2.0 — 1080x1080.

Requirements: Pillow built WITH libraqm. Fonts (SIL OFL) auto-download.

Usage:
  python3 gen_cards.py --image products/buds.jpg --name "Redmi Buds 6 Play" \
      --spec "بطارية ٣٦ ساعة · بلوتوث ٥٫٤" --price 775 --old-price 1400 \
      --off 45 --verified-price --verified-date 2026-11-29 --out out/card1.png

Locks (QA):
  - --price must be an integer (Arabic-Indic digits accepted), sane range.
  - Refuses to render without BOTH --verified-price and --verified-date
    (the date the live page was checked — printed on the card).
  - Claim words (أحسن/أرخص) in name/spec are refused outright.
  - Product image is cut out (border flood-fill), never a white box.
  - Latin names measured/drawn LTR so the right edge is exact.
"""
import argparse, os, re, sys, urllib.request
from collections import deque
from datetime import date
from PIL import Image, ImageDraw, ImageFont, ImageFilter, features

BASE = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.join(BASE, "fonts")
OUT_DIR = os.path.join(BASE, "out")

FONT_FILES = {
    "Cairo-Black.ttf": "https://fonts.gstatic.com/s/cairo/v31/SLXgc1nY6HkvangtZmpQdkhzfH5lkSs2SgRjCAGMQ1z0hEk5W1Q.ttf",
    "Almarai-ExtraBold.ttf": "https://github.com/google/fonts/raw/main/ofl/almarai/Almarai-ExtraBold.ttf",
}

GOLD = (242, 183, 5)
RED = (239, 68, 68)
INK = (25, 20, 5)
STRIKE = (245, 240, 225)          # strikethrough: light, distinct from the red chip
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
WEST_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
CLAIM_WORDS = ("أحسن", "أرخص")
W = H = 1080


def fail(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(2)


def ensure_runtime():
    if not features.check("raqm"):
        fail("Pillow is built WITHOUT libraqm. Reinstall Pillow with libraqm.")
    os.makedirs(FONTS_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, url in FONT_FILES.items():
        path = os.path.join(FONTS_DIR, name)
        if not os.path.exists(path):
            print("downloading font: " + name)
            req = urllib.request.Request(url, headers={"User-Agent": "curl"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
                    f.write(r.read())
            except Exception as e:
                fail("could not download %s (%s); put it in ./fonts manually" % (name, e))


def parse_int(raw, field, lo=1, hi=1000000):
    if raw is None:
        return None
    s = str(raw).strip().translate(WEST_DIGITS).replace("٬", "").replace(",", "")
    try:
        v = int(s)
    except ValueError:
        fail("--%s must be an integer: %r" % (field, raw))
    if not (lo <= v <= hi):
        fail("--%s out of range (%d-%d): %d" % (field, lo, hi, v))
    return v


def fmt_price(v):
    """Integer -> Arabic-Indic with U+066C thousands separator."""
    s = "{:,}".format(v).replace(",", "٬")
    return s.translate(AR_DIGITS)


def is_rtl(s):
    return any('؀' <= ch <= 'ۿ' for ch in s)


def direction_of(s):
    return "rtl" if is_rtl(s) else "ltr"


def tlen(d, s, font):
    return d.textlength(s, font=font, direction=direction_of(s), language="ar")


def text_r(d, right_x, y, s, font, fill):
    """Right-aligned text; direction picked from the script of s."""
    dirn = direction_of(s)
    w = d.textlength(s, font=font, direction=dirn, language="ar")
    kw = dict(font=font, fill=fill, direction=dirn)
    if dirn == "rtl":
        kw["language"] = "ar"
    d.text((right_x - w, y), s, **kw)
    return right_x - w


def text_r_dec(d, right_x, y, s, font, fill):
    """text_r, but draws U+066B (Arabic decimal separator) as a clean dot;
    both brand fonts shape it like a comma, which QA rejected."""
    if "٫" not in s or direction_of(s) != "rtl":
        return text_r(d, right_x, y, s, font, fill)
    right_part, left_part = s.split("٫", 1)
    x = text_r(d, right_x, y, right_part, font, fill)
    size = font.size
    r = max(3, size // 15)
    gap = max(4, size // 14)
    cx = x - gap - r
    asc, _ = font.getmetrics()
    cy = y + asc - r
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
    return text_r(d, x - 2 * (gap + r), y, left_part, font, fill)


def fit(d, s, start, max_w, floor=24, family="black"):
    fn = black if family == "black" else almarai
    size = start
    while size > floor:
        f = fn(size)
        if tlen(d, s, f) <= max_w:
            return f
        size -= 2
    return fn(floor)


def black(size):
    return ImageFont.truetype(os.path.join(FONTS_DIR, "Cairo-Black.ttf"), size)


def almarai(size):
    return ImageFont.truetype(os.path.join(FONTS_DIR, "Almarai-ExtraBold.ttf"), size)


def vgrad(w, h, c1, c2):
    base = Image.new("RGB", (w, h))
    px = base.load()
    for i in range(w):
        t = i / (w - 1)
        c = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))
        for j in range(h):
            px[i, j] = c
    return base


def glow(img, xy, radius, color, alpha):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(layer)
    x, y = xy
    dd.ellipse([x-radius, y-radius, x+radius, y+radius], fill=color + (alpha,))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius * 0.6)))


def dots(dd, color, w, h, step=54):
    for gx in range(28, w, step):
        for gy in range(28, h, step):
            dd.ellipse([gx-1, gy-1, gx+1, gy+1], fill=color)


def cutout(path, thresh=245):
    img = Image.open(path)
    if "A" in img.getbands():
        img = img.convert("RGBA")
        alpha = img.split()[3]
        if alpha.getextrema()[0] < 250:
            bbox = alpha.getbbox()
            return img.crop(bbox) if bbox else img
    img = img.convert("RGB")
    w, h = img.size
    px = img.load()
    bg = bytearray(w * h)
    dq = deque()
    for x in range(w):
        dq.append((x, 0)); dq.append((x, h - 1))
    for y in range(h):
        dq.append((0, y)); dq.append((w - 1, y))
    while dq:
        x, y = dq.popleft()
        if x < 0 or y < 0 or x >= w or y >= h:
            continue
        i = y * w + x
        if bg[i]:
            continue
        r, g, b = px[x, y]
        if not (r >= thresh and g >= thresh and b >= thresh):
            continue
        bg[i] = 1
        dq.extend(((x+1, y), (x-1, y), (x, y+1), (x, y-1)))
    mask = Image.frombytes("L", (w, h), bytes(255 - b * 255 for b in bg))
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    out = img.convert("RGBA")
    out.putalpha(mask)
    bbox = mask.getbbox()
    return out.crop(bbox) if bbox else out


def chip(dd, right_x, y, s, font, bgc, fg=(255, 255, 255), pad_x=20, pad_y=8):
    w = tlen(dd, s, font)
    asc, desc = font.getmetrics()
    box = [right_x - w - 2*pad_x, y, right_x, y + asc + desc + 2*pad_y - 6]
    dd.rounded_rectangle(box, radius=(asc + desc + 2*pad_y)//2, fill=bgc)
    dd.text((right_x - pad_x - w, y + pad_y - 2), s, font=font, fill=fg,
            direction="rtl", language="ar")


def brand_badge(dd, x=50, y=44):
    f_b = almarai(26)
    label = "تقني TAQNI"
    wb = tlen(dd, label, f_b)
    dd.rounded_rectangle([x, y, x+wb+40, y+42], radius=21, fill=GOLD + (255,))
    dd.text((x+20, y+3), label, font=f_b, fill=INK, direction="rtl", language="ar")


def card(image_path, name, spec, price, old_price, off_pct, verified_date):
    img = vgrad(W, H, (24, 18, 6), (58, 42, 9)).convert("RGBA")
    d = ImageDraw.Draw(img)
    dots(d, (220, 180, 90, 24), W, H)
    d.rectangle([0, 0, W, 12], fill=GOLD + (255,))
    brand_badge(d)
    chip(d, W-50, 44, "تقني تسوق", almarai(30), GOLD + (255,), fg=INK)
    # product cut-out
    prod = cutout(image_path)
    bx, by, bw, bh = 70, 250, 470, 620
    scale = min(bw / prod.width, bh / prod.height)
    prod = prod.resize((int(prod.width*scale), int(prod.height*scale)), Image.LANCZOS)
    pcx, pcy = bx + bw//2, by + bh//2
    glow(img, (pcx, pcy), int(bw*0.62), GOLD, 52)
    d = ImageDraw.Draw(img)
    d.ellipse([pcx-bw//2+18, pcy+bh//2-58, pcx+bw//2-18, pcy+bh//2-6],
              fill=(10, 8, 3, 130))
    img.alpha_composite(prod, (pcx - prod.width//2, pcy - prod.height//2))
    d = ImageDraw.Draw(img)
    # right text zone
    RX = W - 60
    f_name = fit(d, name, 64, 520)
    text_r(d, RX, 260, name, f_name, (255, 255, 255))
    if spec:
        f_spec = fit(d, spec, 36, 560, floor=24, family="almarai")
        text_r_dec(d, RX, 420, spec, f_spec, (240, 215, 150))
    f_price = black(120)
    ptxt = fmt_price(price) + " ج"
    text_r(d, RX, 520, ptxt, f_price, GOLD)
    # old price: number struck, currency separate after it (unstruck)
    if old_price:
        f_old = almarai(44)
        ot_num = fmt_price(old_price)
        oy = 706
        x0 = text_r(d, RX, oy, ot_num, f_old, (215, 205, 185))
        asc, desc = f_old.getmetrics()
        sy = oy + int(asc * 0.55)
        d.line([x0 - 4, sy, RX + 4, sy], fill=STRIKE + (230,), width=4)
        x_cur = text_r(d, x0 - 14, oy, "ج", f_old, (215, 205, 185))
        if off_pct:
            chip(d, x_cur - 30, oy - 2, "خصم " + str(off_pct).translate(AR_DIGITS) + "٪",
                 almarai(36), RED + (255,))
    # CTA
    d.rounded_rectangle([50, H-158, W-50, H-92], radius=33, fill=GOLD + (255,))
    f_cta = almarai(40)
    cta = "اللينك في أول كومنت"
    wc = tlen(d, cta, f_cta)
    d.text(((W - wc)/2, H-152), cta, font=f_cta, fill=INK, direction="rtl", language="ar")
    # verification note carries the actual --verified-date
    vd = verified_date
    note = ("السعر متأكد منه من صفحة المنتج الحية يوم %s — بيتغيّر مع العروض"
            % vd.strftime("%Y/%m/%d").translate(AR_DIGITS))
    f_note = almarai(22)
    wn = tlen(d, note, f_note)
    d.text(((W - wn)/2, H-74), note, font=f_note, fill=(170, 150, 110),
           direction="rtl", language="ar")
    return img.convert("RGB")


def parse_date(raw):
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        fail("--verified-date must be YYYY-MM-DD: %r" % raw)


TATWEEL = "\u0640"
DIACRITICS = dict.fromkeys(list(range(0x064B, 0x0660)) + [0x0670], None)


def normalize(s):
    """Canonical Arabic for claim-word checks: strip diacritics and tatweel,
    unify alef forms, taa marbuta and alef maqsura."""
    if not s:
        return s
    s = s.translate(DIACRITICS).replace(TATWEEL, "")
    for a in ("\u0623", "\u0625", "\u0622", "\u0671"):
        s = s.replace(a, "\u0627")
    return s.replace("\u0649", "\u064a").replace("\u0629", "\u0647")


def build(args):
    for s, fld in ((args.name, "name"), (args.spec, "spec")):
        if s and any(normalize(w) in normalize(s) for w in CLAIM_WORDS):
            fail("claim word (أحسن/أرخص) not allowed in --%s for product cards" % fld)
    if not args.name:
        fail("--name is required")
    if not args.image or not os.path.exists(args.image):
        fail("--image must be an existing file")
    if not args.verified_price or not args.verified_date:
        fail("needs BOTH --verified-price and --verified-date YYYY-MM-DD "
             "(live page checked that day)")
    price = parse_int(args.price, "price")
    if price is None:
        fail("--price is required")
    old = parse_int(args.old_price, "old-price")
    off = parse_int(args.off, "off", lo=1, hi=99)
    if off is not None and old is None:
        fail("--off requires --old-price")
    if old is not None:
        if old <= price:
            fail("--old-price must be greater than --price")
        real = round(100 * (1 - price / old))
        if off is not None and abs(real - off) > 1:
            fail("--off %d inconsistent with prices (computed %d%%)" % (off, real))
        off = off if off is not None else real
    vd = parse_date(args.verified_date)
    return card(args.image, args.name, args.spec, price, old, off, vd)


def demo():
    """Regenerate the 3 QA review cards. Prices read live 2026-11-29 22:34-22:35
    from the Jumia listings in products/SOURCES.md; re-verify at publish time.
    Renders are code-drawn (products/render/) — no protected images."""
    vd = date(2026, 11, 29)
    R = os.path.join(BASE, "products", "render")
    card(os.path.join(R, "buds_black.png"), "Redmi Buds 6 Play",
         "بطارية ٣٦ ساعة · بلوتوث ٥٫٤", 775, 1400, 45, vd).save(
        os.path.join(OUT_DIR, "card1_redmi_buds6_play.png"))
    card(os.path.join(R, "r50i_black.png"), "Anker Soundcore R50i",
         "بطارية ٣٠ ساعة · عزل ضوضاء للمكالمات", 855, 1245, 31, vd).save(
        os.path.join(OUT_DIR, "card2_anker_r50i.png"))
    card(os.path.join(R, "powerbank_tan.png"), "Xiaomi Power Bank 20000",
         "شحن سريع ٣٣ واط · كابل مدمج", 1439, 1659, 13, vd).save(
        os.path.join(OUT_DIR, "card3_xiaomi_powerbank.png"))
    print("demo cards written to " + OUT_DIR)


def main():
    p = argparse.ArgumentParser(description="ES-035 product card generator")
    p.add_argument("--image")
    p.add_argument("--name")
    p.add_argument("--spec")
    p.add_argument("--price")
    p.add_argument("--old-price")
    p.add_argument("--off")
    p.add_argument("--verified-price", action="store_true")
    p.add_argument("--verified-date")
    p.add_argument("--out")
    p.add_argument("--demo", action="store_true")
    args = p.parse_args()
    ensure_runtime()
    if args.demo:
        demo()
        return
    img = build(args)
    out = args.out or os.path.join(OUT_DIR, "card.png")
    img.save(out)
    print("saved: " + out)


if __name__ == "__main__":
    main()
