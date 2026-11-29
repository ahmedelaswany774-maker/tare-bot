#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dry-run helper: build a Taqni thumbnail from a video title.

Uses the ES-035 generator (gen_thumbs.py) unchanged, so all its rules apply.
Informational channel only (--channel taqni). This helper never passes a
price or --verified-price / --verified-claim, so a title with a price or an
"أحسن/أرخص" claim is refused here before the generator is even called.
Nothing is uploaded or published.

Usage: python3 make_thumb.py --title "ازاي تعرف إن موبايلك متراقب" [--chip خصوصية] [--sub "..."]
"""
import argparse, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLAIMS = ("أحسن", "أرخص", "افضل", "أفضل")
PRICE_RE = re.compile(r"(\d|[٠-٩])+\s*(ج|جنيه|EGP|LE)\b|(سعر|بسعر|بـ)\s*(\d|[٠-٩])")
MAX_WORDS = 5


def die(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(2)


def split_title(title):
    words = title.replace("|", " ").split()
    if not words:
        die("empty title")
    if len(words) > 2 * MAX_WORDS:
        die("title has %d words; max is %d for a thumbnail (shorten the on-image text)" % (len(words), 2 * MAX_WORDS))
    if len(words) <= MAX_WORDS and len(words) <= 3:
        return " ".join(words), ""
    cut = (len(words) + 1) // 2
    return " ".join(words[:cut]), " ".join(words[cut:])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--title", required=True)
    p.add_argument("--chip", default="تقني")
    p.add_argument("--sub", default="")
    p.add_argument("--platform", choices=["youtube", "tiktok"], default="youtube")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    blob = " ".join((a.title, a.chip, a.sub))
    if any(w in blob for w in CLAIMS):
        die("claim word in title/chip/sub: needs a real verified product, not allowed in this dry run")
    if PRICE_RE.search(blob):
        die("price in title/chip/sub: needs the real product and a verified price, not allowed in this dry run")
    l1, l2 = split_title(a.title)
    cmd = [sys.executable, os.path.join(HERE, "gen_thumbs.py"), "--channel", "taqni",
           "--platform", a.platform, "--line1", l1, "--chip", a.chip, "--out", a.out]
    if l2:
        cmd += ["--line2", l2]
    if a.sub:
        cmd += ["--sub", a.sub]
    print("line1=%r line2=%r" % (l1, l2))
    sys.exit(subprocess.call(cmd))


if __name__ == "__main__":
    main()
