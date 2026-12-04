#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ES-035 unified thumbnail generator v3.2 — Elaswany Studios UI/UX dept.

Requirements: Pillow built WITH libraqm (Arabic shaping). The script checks
this at startup and refuses to run without it.

Usage (CLI):
  python3 gen_thumbs.py --channel taqni --platform youtube \
      --line1 "موبايلك" --line2 "متراقب؟" --chip "خصوصية" \
      --sub "٣ علامات تكشفها فورًا" --out privacy.png

  python3 gen_thumbs.py --channel taqni-shop --line1 "أحسن سماعة" \
      --line2 "بأقل من ٣٠٠؟" --chip "تقني تسوق" --price 299 \
      --verified-price --verified-claim --out shop.png

  python3 gen_thumbs.py --channel qisas --line1 "التهمة" --part 1 \
      --topic "بريء في قفص الاتهام" --out story.png

  python3 gen_thumbs.py --demo        # regenerate the 4 review samples

Rules enforced by the tool (QA v3):
  - Max 2 text lines, 5 words per line.
  - Western digits auto-convert to Arabic-Indic (٢٩٩).
  - Text auto-shrinks to fit its zone; refuses text still too long.
  - A price requires --verified-price; claim words (أحسن/أرخص) require
    --verified-claim (real product, price verified on publish day).
  - YouTube 1280x720 / TikTok 1080x1920. Duration-badge zone
    (x 1195-1272, y 668-708) stays empty; brand badge is top-left.
  - Marker strip never crosses the 60px safe margin.
Fonts (SIL OFL) auto-download into ./fonts on first run.
"""
import argparse, math, os, random, sys, urllib.request

from PIL import Image, ImageDraw, ImageFont, ImageFilter, features

BASE = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.join(BASE, "fonts")
OUT_DIR = os.path.join(BASE, "out")

FONT_FILES = {
    "Cairo-Black.ttf": "https://fonts.gstatic.com/s/cairo/v31/SLXgc1nY6HkvangtZmpQdkhzfH5lkSs2SgRjCAGMQ1z0hEk5W1Q.ttf",
    "Almarai-ExtraBold.ttf": "https://github.com/google/fonts/raw/main/ofl/almarai/Almarai-ExtraBold.ttf",
}

GOLD = (242, 183, 5)
CYAN = (34, 211, 238)
RED = (239, 68, 68)
CREAM = (240, 205, 120)

W, H = 1280, 720          # YouTube 16:9
VW, VH = 1080, 1920       # TikTok 9:16
MARGIN = 60               # safe margin, px
CLAIM_WORDS = ("أحسن", "أرخص")
AR_DIGIT = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def fail(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(2)


def ensure_runtime():
    if not features.check("raqm"):
        fail("Pillow is built WITHOUT libraqm. Arabic text would render "
             "disconnected. Reinstall Pillow with libraqm and retry.")
    os.makedirs(FONTS_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, url in FONT_FILES.items():
        path = os.path.join(FONTS_DIR, name)
        if os.path.exists(path):
            continue
        print("downloading font: " + name)
        req = urllib.request.Request(url, headers={"User-Agent": "curl"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
                f.write(r.read())
        except Exception as e:
            fail("could not download font %s (%s). Put %s in ./fonts manually." % (name, e, name))


def ar(s):
    return s.translate(AR_DIGIT) if s else s


def black(size):
    return ImageFont.truetype(os.path.join(FONTS_DIR, "Cairo-Black.ttf"), size)


def almarai(size):
    return ImageFont.truetype(os.path.join(FONTS_DIR, "Almarai-ExtraBold.ttf"), size)


def tlen(d, s, font):
    return d.textlength(s, font=font, direction="rtl", language="ar")


def fit(d, s, start, max_w, floor=60, family="black"):
    """Shrink font until s fits max_w; refuse below floor."""
    size = start
    fn = black if family == "black" else almarai
    while size > floor:
        f = fn(size)
        if tlen(d, s, f) <= max_w:
            return f
        size -= 4
    fail("text too long to fit even at %dpt: %r" % (floor, s))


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


def check_words(s, field):
    if s and len(s.split()) > 5:
        fail("%s has %d words; maximum is 5: %r" % (field, len(s.split()), s))


def vgrad(w, h, c1, c2, horizontal=True):
    base = Image.new("RGB", (w, h))
    px = base.load()
    n = w if horizontal else h
    for i in range(n):
        t = i / max(n - 1, 1)
        c = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))
        if horizontal:
            for j in range(h):
                px[i, j] = c
        else:
            for j in range(w):
                px[j, i] = c
    return base


def vignette(img, strength=170):
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-w*0.35, -h*0.45, w*1.35, h*1.45], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(160))
    black_ = Image.new("RGB", (w, h), (0, 0, 0))
    inv = mask.point(lambda v: int((255 - v) * strength / 255))
    return Image.composite(black_, img, inv)


def glow(img, xy, radius, color, alpha=90):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x, y = xy
    d.ellipse([x-radius, y-radius, x+radius, y+radius], fill=color + (alpha,))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius * 0.6)))


def rrect(d, box, r, **kw):
    d.rounded_rectangle(box, radius=r, **kw)


def text_rtl(d, right_x, y, s, font, fill):
    w = tlen(d, s, font)
    d.text((right_x - w, y), s, font=font, fill=fill, direction="rtl", language="ar")
    return right_x - w


def marker(d, right_x, y, s, font, color, fg=(255, 255, 255), pad=16, skew=10, canvas_w=W):
    """Highlight strip; right edge clamped to the 60px safe margin."""
    w = tlen(d, s, font)
    asc, desc = font.getmetrics()
    y1 = y + asc + desc - desc // 2
    x0 = right_x - w - pad
    r_edge = min(right_x + pad, canvas_w - MARGIN - skew)
    d.polygon([(x0+skew, y), (r_edge+skew, y), (r_edge-skew, y1), (x0-skew, y1)], fill=color)
    d.text((right_x - w, y), s, font=font, fill=fg, direction="rtl", language="ar")
    return y1, x0


def chip(d, right_x, y, s, font, bg, fg=(255, 255, 255), pad_x=22, pad_y=10):
    w = tlen(d, s, font)
    asc, desc = font.getmetrics()
    h = asc + desc
    box = [right_x - w - 2*pad_x, y, right_x, y + h + 2*pad_y - 6]
    rrect(d, box, r=(h + 2*pad_y)//2, fill=bg)
    d.text((right_x - pad_x - w, y + pad_y - 2), s, font=font, fill=fg,
           direction="rtl", language="ar")


def brand_badge(d, label, color=GOLD, fg=(20, 20, 20), x=60, y=52):
    f_b = almarai(28)
    wb = tlen(d, label, f_b)
    rrect(d, [x, y, x+wb+44, y+46], r=23, fill=color + (255,))
    d.text((x+22, y+4), label, font=f_b, fill=fg, direction="rtl", language="ar")


def dots(d, color, w, h, step=56, r=1):
    for gx in range(30, w, step):
        for gy in range(30, h, step):
            d.ellipse([gx-r, gy-r, gx+r, gy+r], fill=color)


def price_burst(d, cx, cy, outer, price):
    """Star sticker with the price centered inside; ج larger than digits."""
    inner = int(outer * 0.76)
    pts = []
    for i in range(24):
        ang = math.pi * i / 12
        rr = outer if i % 2 == 0 else inner
        pts.append((cx + rr*math.cos(ang), cy + rr*math.sin(ang)))
    d.polygon(pts, fill=RED + (255,))
    f_n, f_j = black(int(outer*0.44)), black(int(outer*0.54))
    s_n, s_j = ar(str(price)), " ج"
    wn, wj = tlen(d, s_n, f_n), tlen(d, s_j, f_j)
    total = wn + wj
    if total > inner * 1.9:  # keep text comfortably inside the sticker
        fail("price %r too wide for the sticker" % price)
    # RTL: digits on the right, ج on their left; both centered as one unit
    d.text((cx + total/2 - wn/2, cy), s_n, font=f_n, fill=(255, 255, 255),
           direction="rtl", language="ar", anchor="mm")
    d.text((cx - total/2 + wj/2, cy), s_j, font=f_j, fill=(255, 255, 255),
           direction="rtl", language="ar", anchor="mm")


def draw_phone(d, px, py, pw, ph):
    rrect(d, [px, py, px+pw, py+ph], r=int(pw*0.15), fill=(10, 22, 44, 255),
          outline=(90, 200, 240, 255), width=max(4, pw//60))
    rrect(d, [px+pw*0.06, py+ph*0.037, px+pw*0.94, py+ph*0.963],
          r=int(pw*0.11), fill=(14, 30, 58, 255))
    rrect(d, [px+pw//2-pw*0.15, py+ph*0.06, px+pw//2+pw*0.15, py+ph*0.06+ph*0.033],
          r=8, fill=(6, 14, 30, 255))
    cx, cy = px+pw//2, py+ph//2 + ph*0.03
    for rr, a in ((pw*0.39, 60), (pw*0.28, 90), (pw*0.18, 130)):
        d.ellipse([cx-rr, cy-rr, cx+rr, cy+rr], outline=(80, 200, 240, a),
                  width=max(3, pw//75))
    r = pw*0.08
    d.ellipse([cx-r, cy-r, cx+r, cy+r], fill=RED + (255,))
    d.ellipse([cx-r, cy-r, cx+r, cy+r], outline=(255, 170, 170, 255), width=3)
    d.ellipse([cx-r//3, cy-r//3, cx+r//3, cy+r//3], fill=(255, 255, 255, 255))
    wf = almarai(max(20, pw//10))
    d.text((px+pw*0.13, py+ph*0.13), "!", font=wf, fill=RED + (255,))
    d.text((px+pw*0.81, py+ph*0.79), "!", font=wf, fill=RED + (255,))


def draw_earbuds(d, cx, cy, cr):
    d.ellipse([cx-cr, cy-cr, cx+cr, cy+cr], fill=(20, 16, 6, 255),
              outline=GOLD + (255,), width=max(4, cr//30))
    d.ellipse([cx-cr+cr*0.14, cy-cr+cr*0.14, cx+cr-cr*0.14, cy+cr-cr*0.14],
              fill=(36, 28, 10, 255))
    for sx in (-cr*0.37, cr*0.37):
        bx, by = cx+sx, cy-cr*0.13
        u = cr / 185.0
        rrect(d, [bx-30*u, by-60*u, bx+30*u, by+40*u], r=28*u, fill=(240, 240, 245, 255))
        rrect(d, [bx-10*u, by+20*u, bx+10*u, by+116*u], r=10*u, fill=(205, 205, 215, 255))
        d.ellipse([bx-16*u, by-76*u, bx+16*u, by-44*u], fill=(240, 240, 245, 255))


def draw_door(d, dx, dy, dw, dh):
    d.rectangle([dx-dw*0.11, dy-dh*0.046, dx+dw*1.11, dy+dh*1.046], fill=(15, 9, 6, 255))
    d.rectangle([dx, dy, dx+dw, dy+dh], fill=(238, 202, 108, 255))
    d.polygon([(dx+6, dy+4), (dx+dw*0.73, dy+dh*0.11), (dx+dw*0.73, dy+dh*0.89),
               (dx+6, dy+dh-4)], fill=(28, 16, 10, 255))
    d.ellipse([dx+dw*0.6, dy+dh//2-8, dx+dw*0.6+16, dy+dh//2+8],
              fill=(220, 190, 120, 255))


def grain(d, w, h, seed=7, n=6000):
    rnd = random.Random(seed)
    for _ in range(n):
        x, y = rnd.randrange(w), rnd.randrange(h)
        v = rnd.randrange(18, 60)
        d.point((x, y), fill=(v, v, v, 26))


# ----------------------------------------------------------------- templates
def t_tech_yt(line1, line2, chip_, sub):
    img = vgrad(W, H, (7, 15, 32), (16, 38, 74)).convert("RGBA")
    glow(img, (290, 380), 300, CYAN, 34)
    glow(img, (1150, 60), 200, CYAN, 20)
    d = ImageDraw.Draw(img)
    dots(d, (120, 170, 220, 26), W, H)
    d.rectangle([0, 0, W, 10], fill=GOLD + (255,))
    draw_phone(d, 120, 150, 300, 480)
    chip(d, W-60, 56, chip_, almarai(32), RED + (255,))
    f1 = fit(d, line1, 120, 700)
    text_rtl(d, W-70, 150, line1, f1, (255, 255, 255))
    if line2:
        f2 = fit(d, line2, 120, 660)
        marker(d, W-70, 364, line2, f2, RED + (255,))
    if sub:
        f3 = fit(d, sub, 42, 700, floor=26, family="almarai")
        text_rtl(d, W-70, 578, sub, f3, (190, 220, 245))
    brand_badge(d, "تقني TAQNI")
    return vignette(img.convert("RGB"), 110)


def t_shop_yt(line1, line2, chip_, sub, price):
    img = vgrad(W, H, (24, 18, 6), (58, 42, 9)).convert("RGBA")
    glow(img, (300, 400), 300, GOLD, 50)
    d = ImageDraw.Draw(img)
    dots(d, (220, 180, 90, 24), W, H)
    d.rectangle([0, 0, W, 10], fill=GOLD + (255,))
    draw_earbuds(d, 280, 410, 175)
    if price:
        price_burst(d, 330, 165, 96, price)
    chip(d, W-60, 56, chip_, almarai(32), GOLD + (255,), fg=(25, 20, 5))
    f1 = fit(d, line1, 112, 690)
    text_rtl(d, W-70, 160, line1, f1, (255, 255, 255))
    if line2:
        f2 = fit(d, line2, 112, 660)
        marker(d, W-70, 336, line2, f2, GOLD + (255,), fg=(25, 20, 5))
    if sub:
        f3 = fit(d, sub, 42, 700, floor=26, family="almarai")
        text_rtl(d, W-70, 566, sub, f3, (245, 220, 155))
    brand_badge(d, "تقني TAQNI")
    return vignette(img.convert("RGB"), 110)


def t_qisas_yt(title, part, topic):
    img = vgrad(W, H, (26, 13, 8), (9, 6, 4)).convert("RGBA")
    glow(img, (310, 370), 250, (232, 184, 75), 36)
    d = ImageDraw.Draw(img)
    draw_door(d, 200, 110, 220, 520)
    grain(d, W, H)
    img2 = vignette(img.convert("RGB"), 200).convert("RGBA")
    d = ImageDraw.Draw(img2)
    d.rectangle([0, 0, W, 10], fill=(232, 184, 75, 255))
    d.rectangle([0, H-10, W, H], fill=(232, 184, 75, 255))  # gold bottom bar (cinematic frame)
    chip(d, W-60, 56, "رواية عربية مسموعة", almarai(30), (58, 34, 14, 255), fg=(240, 210, 140))
    f_t = fit(d, title, 170, 640)
    text_rtl(d, W-70, 180, title, f_t, CREAM)
    if part:
        f_c = almarai(42)
        s = "البارت " + ar(str(part))
        wc = tlen(d, s, f_c)
        asc, desc = f_c.getmetrics()
        box = [W-70-wc-56, 520, W-70, 520+asc+desc+12]
        rrect(d, box, r=34, outline=(232, 184, 75, 255), width=4)
        d.text((W-70-28-wc, 526), s, font=f_c, fill=(240, 215, 150),
               direction="rtl", language="ar")
    if topic:
        f3 = fit(d, topic, 36, 640, floor=24, family="almarai")
        asc, desc = f3.getmetrics()
        y_top = min(612, 664 - (asc + desc) - 2)  # topic line must end before y=664
        text_rtl(d, W-70, y_top, topic, f3, (200, 170, 130))
    brand_badge(d, "قصص واقعية", color=(232, 184, 75), fg=(30, 18, 8))
    return img2.convert("RGB")


def t_tech_tt(line1, line2, chip_, sub):
    img = vgrad(VW, VH, (7, 15, 32), (16, 38, 74), horizontal=False).convert("RGBA")
    glow(img, (540, 1180), 420, CYAN, 34)
    d = ImageDraw.Draw(img)
    dots(d, (120, 170, 220, 26), VW, VH, step=64)
    d.rectangle([0, 0, VW, 14], fill=GOLD + (255,))
    chip(d, VW-60, 90, chip_, almarai(44), RED + (255,))
    f1 = fit(d, line1, 150, VW-160)
    text_rtl(d, VW-70, 280, line1, f1, (255, 255, 255))
    if line2:
        f2 = fit(d, line2, 150, VW-190)
        marker(d, VW-70, 560, line2, f2, RED + (255,), canvas_w=VW)
    if sub:
        f3 = fit(d, sub, 56, VW-160, floor=34, family="almarai")
        text_rtl(d, VW-70, 850, sub, f3, (190, 220, 245))
    draw_phone(d, (VW-480)//2, 1030, 480, 760)
    brand_badge(d, "تقني TAQNI", x=60, y=86)
    return vignette(img.convert("RGB"), 100)


def t_shop_tt(line1, line2, chip_, sub, price):
    img = vgrad(VW, VH, (24, 18, 6), (58, 42, 9), horizontal=False).convert("RGBA")
    glow(img, (540, 1300), 420, GOLD, 46)
    d = ImageDraw.Draw(img)
    dots(d, (220, 180, 90, 24), VW, VH, step=64)
    d.rectangle([0, 0, VW, 14], fill=GOLD + (255,))
    chip(d, VW-60, 90, chip_, almarai(44), GOLD + (255,), fg=(25, 20, 5))
    f1 = fit(d, line1, 130, VW-160)
    text_rtl(d, VW-70, 300, line1, f1, (255, 255, 255))
    if line2:
        f2 = fit(d, line2, 130, VW-190)
        marker(d, VW-70, 520, line2, f2, GOLD + (255,), fg=(25, 20, 5), canvas_w=VW)
    if sub:
        f3 = fit(d, sub, 54, VW-160, floor=34, family="almarai")
        text_rtl(d, VW-70, 800, sub, f3, (245, 220, 155))
    draw_earbuds(d, 540, 1330, 300)
    if price:
        price_burst(d, 770, 1050, 150, price)
    brand_badge(d, "تقني TAQNI", x=60, y=86)
    return vignette(img.convert("RGB"), 100)


def t_qisas_tt(title, part, topic):
    img = vgrad(VW, VH, (26, 13, 8), (9, 6, 4), horizontal=False).convert("RGBA")
    glow(img, (540, 1400), 380, (232, 184, 75), 34)
    d = ImageDraw.Draw(img)
    draw_door(d, 390, 1080, 300, 640)
    grain(d, VW, VH)
    img2 = vignette(img.convert("RGB"), 190).convert("RGBA")
    d = ImageDraw.Draw(img2)
    d.rectangle([0, 0, VW, 14], fill=(232, 184, 75, 255))
    d.rectangle([0, VH-14, VW, VH], fill=(232, 184, 75, 255))
    chip(d, VW-60, 90, "رواية عربية مسموعة", almarai(42), (58, 34, 14, 255), fg=(240, 210, 140))
    f_t = fit(d, title, 170, VW-160)
    text_rtl(d, VW-70, 330, title, f_t, CREAM)
    if part:
        f_c = almarai(56)
        s = "البارت " + ar(str(part))
        wc = tlen(d, s, f_c)
        asc, desc = f_c.getmetrics()
        box = [VW-70-wc-64, 640, VW-70, 640+asc+desc+16]
        rrect(d, box, r=44, outline=(232, 184, 75, 255), width=5)
        d.text((VW-70-32-wc, 648), s, font=f_c, fill=(240, 215, 150),
               direction="rtl", language="ar")
    if topic:
        f3 = fit(d, topic, 48, VW-160, floor=30, family="almarai")
        text_rtl(d, VW-70, 830, topic, f3, (200, 170, 130))
    brand_badge(d, "قصص واقعية", color=(232, 184, 75), fg=(30, 18, 8), x=60, y=86)
    return img2.convert("RGB")


TEMPLATES = {
    ("taqni", "youtube"): t_tech_yt,
    ("taqni", "tiktok"): t_tech_tt,
    ("taqni-shop", "youtube"): t_shop_yt,
    ("taqni-shop", "tiktok"): t_shop_tt,
    ("qisas", "youtube"): t_qisas_yt,
    ("qisas", "tiktok"): t_qisas_tt,
}


def parse_price(raw):
    """--price must be an integer in a sane EGP range; Arabic-Indic digits ok."""
    if raw is None:
        return None
    western = str(raw).strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    try:
        price = int(western)
    except ValueError:
        fail("--price must be an integer number of pounds: %r" % raw)
    if not (1 <= price <= 1000000):
        fail("--price out of reasonable range (1-1000000 EGP): %d" % price)
    return price


def build(args):
    line1, line2 = ar(args.line1), ar(args.line2)
    if args.break_after is not None:
        words = " ".join(x for x in (line1, line2) if x).split()
        if not 1 <= args.break_after < len(words):
            fail("--break-after must be between 1 and %d for this title" % (len(words) - 1))
        line1, line2 = " ".join(words[:args.break_after]), " ".join(words[args.break_after:])
    sub, chip_ = ar(args.sub), ar(args.chip)
    topic = ar(args.topic)
    for s, name in ((line1, "line1"), (line2, "line2"), (sub, "sub"), (topic, "topic")):
        check_words(s, name)
    if not line1:
        fail("--line1 is required")
    blob = normalize(" ".join(x for x in (line1, line2, sub, topic, chip_) if x))
    if any(normalize(w) in blob for w in CLAIM_WORDS) and not args.verified_claim:
        fail("claim word (أحسن/أرخص) needs --verified-claim "
             "(real product, verified on publish day)")
    price = parse_price(args.price)
    if price is not None and not args.verified_price:
        fail("--price needs --verified-price (price checked on publish day)")
    if args.channel == "qisas":
        if not topic:
            fail("qisas thumbs need --topic (episode subject line)")
        return t_qisas_yt(line1, args.part, topic) if args.platform == "youtube" \
            else t_qisas_tt(line1, args.part, topic)
    if args.channel == "taqni-shop":
        return t_shop_yt(line1, line2, chip_ or "تقني تسوق", sub, price) \
            if args.platform == "youtube" \
            else t_shop_tt(line1, line2, chip_ or "تقني تسوق", sub, price)
    return t_tech_yt(line1, line2, chip_ or "تقني", sub) if args.platform == "youtube" \
        else t_tech_tt(line1, line2, chip_ or "تقني", sub)


def demo():
    t_tech_yt("موبايلك", "متراقب؟", "خصوصية", "٣ علامات تكشفها فورًا").save(
        os.path.join(OUT_DIR, "thumb1_taqni_privacy.png"))
    t_shop_yt("أحسن سماعة", "بأقل من ٣٠٠؟", "تقني تسوق", "اللينك في أول كومنت", 299).save(
        os.path.join(OUT_DIR, "thumb2_taqni_shopping_INTERNAL.png"))
    t_qisas_yt("التهمة", 1, "بريء في قفص الاتهام").save(
        os.path.join(OUT_DIR, "thumb3_qisas_story.png"))
    t_tech_tt("موبايلك", "متراقب؟", "خصوصية", "٣ علامات تكشفها فورًا").save(
        os.path.join(OUT_DIR, "thumb4_taqni_privacy_tiktok_9x16.png"))
    print("demo thumbs written to " + OUT_DIR)


def main():
    p = argparse.ArgumentParser(description="ES-035 thumbnail generator")
    p.add_argument("--channel", choices=["taqni", "taqni-shop", "qisas"])
    p.add_argument("--platform", choices=["youtube", "tiktok"], default="youtube")
    p.add_argument("--line1")
    p.add_argument("--break-after", type=int, metavar="N",
                   help="split the title into line1/line2 after word N")
    p.add_argument("--line2")
    p.add_argument("--chip")
    p.add_argument("--sub")
    p.add_argument("--part")
    p.add_argument("--topic")
    p.add_argument("--price")
    p.add_argument("--verified-price", action="store_true")
    p.add_argument("--verified-claim", action="store_true")
    p.add_argument("--out")
    p.add_argument("--demo", action="store_true")
    args = p.parse_args()
    ensure_runtime()  # after parsing, so --help never downloads fonts
    if args.demo:
        demo()
        return
    if not args.channel:
        fail("--channel is required (or use --demo)")
    img = build(args)
    out = args.out or os.path.join(
        OUT_DIR, "thumb_%s_%s.png" % (args.channel, args.platform))
    img.save(out)
    print("saved: " + out)


if __name__ == "__main__":
    main()
