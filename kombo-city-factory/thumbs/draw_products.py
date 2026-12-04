#!/usr/bin/env python3
"""ES-035 — code-drawn product renders (option ج: no protected images).
Vector-style, drawn with PIL at 2x supersampling, transparent background.
Outputs to products/render/."""
import math, os
from PIL import Image, ImageDraw, ImageFilter

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "products", "render")
os.makedirs(OUT, exist_ok=True)
SS = 2  # supersample factor


def canvas(w, h):
    return Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))


def finish(img, w, h, path):
    bbox = img.split()[3].getbbox()
    if bbox:
        l, t, r, b = bbox
        m = 12
        assert l > m and t > m and img.width - r > m and img.height - b > m, \
            "%s touches canvas edge: bbox=%s size=%s" % (path, bbox, img.size)
    img = img.resize((w, h), Image.LANCZOS)
    img.save(path)
    print("wrote", path)


def rrect(d, box, r, fill):
    d.rounded_rectangle(box, radius=r, fill=fill)


def vgrad_layer(w, h, top, bottom):
    """Vertical gradient RGBA layer."""
    g = Image.new("RGBA", (1, 256))
    px = g.load()
    for y in range(256):
        t = y / 255
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(4))
    return g.resize((w, h))


def shade(layer, box, color, blur, alpha):
    """Soft radial shade ellipse composited on layer."""
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse(box, fill=color + (alpha,))
    layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))


# ---------------------------------------------------------------- white buds
def bud_v2(size, facing=1, dark=True):
    """Realistic stemless bud: glossy body + protruding silicone ear tip.
    facing=1 tip points down-left, -1 down-right. Layer margins keep every
    shade fully inside (no clipped edges)."""
    W = int(size * 1.7)
    H = int(size * 1.85)
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    cx, cy = W * SS // 2, int(H * SS * 0.40)
    bw, bh = int(size * SS), int(size * 1.04 * SS)

    def clamp(box):
        return [max(0, int(box[0])), max(0, int(box[1])),
                min(im.width, int(box[2])), min(im.height, int(box[3]))]

    # --- silicone tip (behind body, protruding)
    tx = cx - facing * int(size * 0.30 * SS)
    ty = cy + int(size * 0.42 * SS)
    tw, th = int(size * 0.46 * SS), int(size * 0.42 * SS)
    d = ImageDraw.Draw(im)
    d.ellipse([tx - tw // 2, ty - th // 2, tx + tw // 2, ty + th // 2],
              fill=(58, 60, 67, 255))
    shade(im, clamp([tx - tw * 0.5, ty - th * 0.1, tx + tw * 0.55, ty + th * 0.6]),
          (20, 21, 25), 22 * SS // 2, 170)
    thl = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(thl).ellipse(
        [tx - tw * 0.30, ty - th * 0.36, tx + tw * 0.02, ty - th * 0.02],
        fill=(120, 126, 138, 90))
    im.alpha_composite(thl.filter(ImageFilter.GaussianBlur(10 * SS // 2)))
    # nozzle ring where tip meets body
    d = ImageDraw.Draw(im)
    nx = cx - facing * int(size * 0.20 * SS)
    ny = cy + int(size * 0.30 * SS)
    nr = int(size * 0.17 * SS)
    d.ellipse([nx - nr, ny - nr, nx + nr, ny + nr], fill=(24, 25, 30, 255))

    # --- glossy body (squircle, like the actual pebble-shaped bud)
    x0, y0 = cx - bw // 2, cy - bh // 2
    body_r = int(bw * 0.42)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=body_r, fill=(44, 46, 54, 255))
    shade(im, clamp([x0 + bw * 0.34, y0 + bh * 0.50, x0 + bw * 1.05, y0 + bh * 1.08]),
          (0, 0, 0), 55 * SS // 2, 175)
    shade(im, clamp([x0 + bw * 0.64, y0 + bh * 0.24, x0 + bw * 1.05, y0 + bh * 0.9]),
          (0, 0, 0), 45 * SS // 2, 120)
    # wide soft sheen top-left
    hl = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(hl).ellipse(
        [x0 + bw * (0.16 if facing > 0 else 0.38), y0 + bh * 0.06,
         x0 + bw * (0.62 if facing > 0 else 0.84), y0 + bh * 0.48],
        fill=(165, 175, 195, 30))
    im.alpha_composite(hl.filter(ImageFilter.GaussianBlur(32 * SS // 2)))
    # rim light top-left
    rim = Image.new("RGBA", im.size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.arc([x0, y0, x0 + bw, y0 + bh], start=140, end=300,
           fill=(168, 178, 198, 200), width=5 * SS)
    rd.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=body_r,
                         outline=(140, 150, 168, 60), width=2 * SS)
    im.alpha_composite(rim.filter(ImageFilter.GaussianBlur(2.5 * SS)))
    # mic pinhole near outer lower edge
    d = ImageDraw.Draw(im)
    mx = x0 + bw * (0.30 if facing > 0 else 0.70)
    my = y0 + bh * 0.78
    d.ellipse([mx - 5 * SS, my - 5 * SS, mx + 5 * SS, my + 5 * SS],
              fill=(18, 19, 23, 255))
    d.ellipse([mx - 2 * SS, my - 2 * SS, mx + 2 * SS, my + 2 * SS],
              fill=(8, 8, 10, 255))
    return im


def render_buds(dark, out):
    W, H = 1060, 1360
    img = canvas(W, H)
    back = bud_v2(430, facing=-1).rotate(10, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(back, (int(W * SS * 0.20), int(H * SS * 0.02)))
    front = bud_v2(560, facing=1).rotate(-8, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(front, (int(W * SS * 0.02), int(H * SS * 0.22)))
    finish(img, W, H, os.path.join(OUT, out))


# ---------------------------------------------------------------- black stem buds
def bud_black(size):
    """Stem-style bud: head + stem, on its own layer."""
    w = int(size * 0.95)
    h = int(size * 1.55)
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    hr = int(size * 0.46 * SS)  # head radius
    cx = im.width // 2
    cy = hr + int(size * 0.05 * SS)
    # stem
    sw = int(size * 0.30 * SS)
    st_y0 = cy + int(hr * 0.35)
    st_y1 = st_y0 + int(size * 0.98 * SS)
    rrect(d, [cx - sw // 2, st_y0, cx + sw // 2, st_y1], sw // 2, (23, 24, 28, 255))
    # stem side shading + edge light
    shade(im, [cx - sw // 2 - 10, st_y0, cx - sw // 2 + sw * 0.45, st_y1],
          (0, 0, 0), 16 * SS // 2, 120)
    el = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(el).line([cx + sw * 0.32, st_y0 + sw * 0.5, cx + sw * 0.32, st_y1 - sw * 0.5],
                            fill=(120, 126, 138, 150), width=5 * SS)
    im.alpha_composite(el.filter(ImageFilter.GaussianBlur(4 * SS)))
    # silver tip closing the stem end
    ry = st_y1 - int(sw * 0.52)
    d.rounded_rectangle([cx - sw // 2, ry, cx + sw // 2, st_y1],
                        radius=int(sw * 0.26), fill=(150, 156, 168, 255))
    hl3 = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(hl3).line([cx - sw * 0.18, ry + 4 * SS, cx - sw * 0.18, st_y1 - 6 * SS],
                             fill=(210, 216, 226, 160), width=3 * SS)
    im.alpha_composite(hl3.filter(ImageFilter.GaussianBlur(2 * SS)))
    # head
    d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=(28, 29, 34, 255))
    shade(im, [cx - hr * 0.2, cy + hr * 0.1, cx + hr * 1.15, cy + hr * 1.2],
          (0, 0, 0), 40 * SS // 2, 160)
    hl = Image.new("RGBA", im.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.arc([cx - hr, cy - hr, cx + hr, cy + hr], start=120, end=310,
           fill=(170, 180, 198, 190), width=5 * SS)
    im.alpha_composite(hl.filter(ImageFilter.GaussianBlur(5 * SS)))
    # driver mesh: small, on the inner edge
    mr = int(hr * 0.18)
    d.ellipse([cx + hr * 0.66 - mr, cy - mr, cx + hr * 0.66 + mr, cy + mr],
              fill=(12, 13, 16, 150))
    return im


def render_r50i_black():
    W, H = 1000, 1300
    img = canvas(W, H)
    back = bud_black(430).rotate(12, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(back, (int(W * SS * 0.42), int(H * SS * 0.10)))
    front = bud_black(560).rotate(-7, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(front, (int(W * SS * 0.12), int(H * SS * 0.22)))
    finish(img, W, H, os.path.join(OUT, "r50i_black.png"))


# ---------------------------------------------------------------- tan powerbank
def render_powerbank_tan():
    W, H = 980, 1320
    img = canvas(W, H)
    d = ImageDraw.Draw(img)
    bw, bh = int(W * 0.56 * SS), int(H * 0.74 * SS)
    x0, y0 = int(W * SS * 0.26), int(H * SS * 0.10)
    r = int(bw * 0.20)
    # body: rounded-rect mask over tan gradient
    body = vgrad_layer(bw, bh, (242, 229, 206, 255), (219, 196, 158, 255))
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw, bh], radius=r, fill=255)
    img.paste(body, (x0, y0), mask)
    # inner shading (subtle, bottom-right corner)
    shade(img, [x0 + bw * 0.62, y0 + bh * 0.66,
                min(int(x0 + bw * 1.12), img.width - 30), min(int(y0 + bh * 1.12), img.height - 30)],
          (178, 152, 112), 80 * SS // 2, 70)
    # top highlight
    hl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(hl).rounded_rectangle(
        [x0 + r * 0.5, y0 + int(bh * 0.03), x0 + bw - r * 0.5, y0 + int(bh * 0.16)],
        radius=r // 2, fill=(255, 250, 238, 130))
    img.alpha_composite(hl.filter(ImageFilter.GaussianBlur(20 * SS)))
    # integrated cable loop on the left: one clean half-ellipse
    cable = Image.new("RGBA", img.size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(cable)
    cw = int(34 * SS)
    cx = x0 - int(W * SS * 0.085)
    cd.arc([cx, y0 + int(bh * 0.14), x0 + int(bw * 0.14), y0 + int(bh * 1.04)],
           start=90, end=270, fill=(188, 160, 118, 255), width=cw)
    img.alpha_composite(cable.filter(ImageFilter.GaussianBlur(1.5 * SS)))
    csh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(csh).arc([cx, y0 + int(bh * 0.14), x0 + int(bw * 0.14), y0 + int(bh * 1.04)],
                            start=90, end=270, fill=(140, 112, 74, 200), width=cw // 3)
    img.alpha_composite(csh.filter(ImageFilter.GaussianBlur(3 * SS)))
    # USB-C port at top
    pw = int(bw * 0.16)
    d.rounded_rectangle([x0 + (bw - pw) // 2, y0 + int(bh * 0.055),
                         x0 + (bw + pw) // 2, y0 + int(bh * 0.085)],
                        radius=int(bh * 0.015), fill=(120, 96, 60, 255))
    # wattage marking (generic, no logos)
    from PIL import ImageFont
    fdir = os.path.join(BASE, "fonts")
    fp = os.path.join(fdir, "Cairo-Black.ttf")
    f = ImageFont.truetype(fp, int(bw * 0.17))
    t = "33W"
    bb = d.textbbox((0, 0), t, font=f)
    d.text((x0 + (bw - (bb[2] - bb[0])) // 2 - bb[0], y0 + int(bh * 0.40)),
           t, font=f, fill=(196, 168, 126, 255))
    f2 = ImageFont.truetype(fp, int(bw * 0.075))
    t2 = "20000mAh"
    bb2 = d.textbbox((0, 0), t2, font=f2)
    d.text((x0 + (bw - (bb2[2] - bb2[0])) // 2 - bb2[0], y0 + int(bh * 0.545)),
           t2, font=f2, fill=(208, 184, 146, 255))
    finish(img, W, H, os.path.join(OUT, "powerbank_tan.png"))


if __name__ == "__main__":
    render_buds(True, "buds_black.png")
    render_r50i_black()
    render_powerbank_tan()
