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
CLAIMS = ("احسن", "ارخص", "افضل", "اغلي", "اقوي", "الاول", "رقم 1", "رقم ١")  # compared after normalize()
_DIG = "0-9\u0660-\u0669\u06f0-\u06f9"
_TATWEEL = "\u0640"
# any number glued to the Arabic "ب" prefix (ب must start the word, so "توب 5" is fine) (bi / ba / tatweel-stretched), with or without currency
PRICE_RES = (
    re.compile("(?<![\u0621-\u064a])ب" + _TATWEEL + "*\\s*[" + _DIG + "]"),
    re.compile("[" + _DIG + "]+\\s*(ج|جنيه|جم|egp|le|l\\.e|pounds?|usd|dollars?|\\$|ريال|دولار)(?![a-z\u0621-\u064a])", re.I),
    re.compile("(سعر|بسعر|السعر|اسعار|تخفيض|خصم|عرض)\\s*[" + _DIG + "]"),
    re.compile("(اقل|اكتر|اكثر|بس|فقط|تحت|حتي|لحد)\\s*(من\\s*)?[" + _DIG + "]{2,}"),
    re.compile("[" + _DIG + "]{3,}"),  # any 3+ digit number is treated as a possible price
)
MAX_WORDS = 5


def normalize(text):
    """Fold Arabic letter variants so claim words cannot slip through spelling."""
    text = re.sub("[\u0610-\u061a\u064b-\u065f\u0670\u0640]", "", text)  # tashkeel + tatweel
    text = re.sub("[\u0622\u0623\u0625\u0671]", "\u0627", text)  # alef variants -> ا
    text = text.replace("\u0649", "\u064a").replace("\u0629", "\u0647")  # ى->ي ة->ه
    text = text.translate(str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789"))
    return text.lower()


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
    raw = blob
    nblob = normalize(blob)
    if any(w in nblob for w in CLAIMS):
        die("claim word in title/chip/sub: needs a real verified product, not allowed in this dry run")
    # check both the raw text (tatweel is meaningful for the "ب" rule) and the normalized text
    if any(r.search(raw) or r.search(nblob) for r in PRICE_RES):
        die("price/number-as-price in title/chip/sub: needs the real product and a verified price, not allowed in this dry run")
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
