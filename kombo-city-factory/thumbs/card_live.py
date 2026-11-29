#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dry run: build a Taqni shopping card at publish time with a live price.

Price rules (decided by the owner side, QA-checked):
  1. Try to read the price from the product page on the runner (schema.org JSON-LD).
  2. If the runner is blocked, use the price a person read in a browser, but only
     if it was read within MAX_AGE_MIN minutes of now (UTC) and the page URL matches.
  3. If both exist and differ, REFUSE (price changed).
  4. After rendering, read the page again from the runner when possible; if the
     price moved, delete the card and REFUSE.
  5. No usable price at all: REFUSE. Nothing is published; the card is a build artifact.

The card is rendered by gen_cards.py (ES-035) unchanged, with --verified-price and
--verified-date set to today's Cairo date.
"""
import argparse, re, datetime as dt, json, os, re, subprocess, sys, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_AGE_MIN = 30
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


EV = {}
EV_PATH = [None]


def die(msg, code=2):
    print("REFUSED: " + msg, file=sys.stderr)
    if EV_PATH[0]:
        EV["status"] = "REFUSED"
        EV["refusal"] = msg
        try:
            json.dump(EV, open(EV_PATH[0], "w"), ensure_ascii=False, indent=1)
        except Exception:
            pass
    sys.exit(code)


def runner_price(url):
    """Return (price:int, name:str) from JSON-LD, or raise."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ar,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status != 200:
            raise RuntimeError("HTTP %d" % r.status)
        html = r.read().decode("utf-8", "replace")
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get("@type") == "Product" and isinstance(x.get("offers"), dict):
                    o = x["offers"]
                    if str(o.get("priceCurrency")) != "EGP":
                        raise RuntimeError("currency is not EGP")
                    if "InStock" not in str(o.get("availability", "")):
                        raise RuntimeError("not in stock")
                    return int(round(float(o["price"]))), str(x.get("name", ""))
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
    raise RuntimeError("no Product offer in page")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="JSON file: url,name,spec,image,browser_price,browser_read_at_utc,browser_url")
    ap.add_argument("--out", required=True)
    ap.add_argument("--evidence", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    url = cfg["url"]
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(ZoneInfo("Africa/Cairo")).date().isoformat()
    ev = EV
    EV_PATH[0] = a.evidence
    ev.update({"url": url, "listing_id": (re.findall(r"-(\d+)\.html", url) or [""])[-1], "checked_utc": now.isoformat(timespec="seconds"), "verified_date": today})

    p_runner = None
    try:
        p_runner, rname = runner_price(url)
        ev["runner"] = {"ok": True, "price": p_runner}
        print("runner price: %d EGP" % p_runner)
    except Exception as e:
        ev["runner"] = {"ok": False, "error": str(e)[:120]}
        print("runner fetch failed: %s" % e)

    p_browser = None
    if cfg.get("browser_price"):
        try:
            read_at = dt.datetime.fromisoformat(cfg["browser_read_at_utc"].replace("Z", "+00:00"))
        except Exception:
            die("browser_read_at_utc missing or invalid")
        age = (now - read_at).total_seconds() / 60
        ev["browser"] = {"price": int(cfg["browser_price"]), "read_at_utc": cfg["browser_read_at_utc"], "age_min": round(age, 1)}
        if cfg.get("browser_url") != url:
            die("browser price was read on a different URL")
        if age > MAX_AGE_MIN or age < -2:
            die("browser price is %.0f min old (limit %d): read it again" % (age, MAX_AGE_MIN))
        p_browser = int(cfg["browser_price"])

    if cfg.get("browser2_price") is not None:
        try:
            r2 = dt.datetime.fromisoformat(cfg["browser2_read_at_utc"].replace("Z", "+00:00"))
        except Exception:
            die("browser2_read_at_utc missing or invalid")
        age2 = (now - r2).total_seconds() / 60
        ev["browser2"] = {"price": int(cfg["browser2_price"]), "read_at_utc": cfg["browser2_read_at_utc"], "age_min": round(age2, 1), "config": cfg.get("browser2_config", "")}
        if cfg.get("browser2_url") != url:
            die("second browser read was on a different URL")
        if age2 > MAX_AGE_MIN or age2 < -2:
            die("second browser read is %.0f min old (limit %d)" % (age2, MAX_AGE_MIN))
        if p_browser is not None and int(cfg["browser2_price"]) != p_browser:
            die("two browser reads disagree: %d vs %d" % (p_browser, int(cfg["browser2_price"])))
        if p_browser is None:
            p_browser = int(cfg["browser2_price"])
    elif p_runner is None:
        ev["warning"] = "browser price has no independent second read"

    if p_runner is None and p_browser is None:
        json.dump(ev, open(a.evidence, "w"), ensure_ascii=False, indent=1)
        die("no live price from the runner and no fresh browser price")
    if p_runner is not None and p_browser is not None and p_runner != p_browser:
        json.dump(ev, open(a.evidence, "w"), ensure_ascii=False, indent=1)
        die("price changed: runner %d vs browser %d" % (p_runner, p_browser))
    price = p_runner if p_runner is not None else p_browser
    ev["price_used"] = price
    ev["source"] = "runner" if p_runner is not None else "browser"
    ev["status"] = "rendering"

    cmd = [sys.executable, os.path.join(HERE, "gen_cards.py"), "--image", os.path.join(HERE, cfg["image"]),
           "--name", cfg["name"], "--spec", cfg["spec"], "--price", str(price),
           "--verified-price", "--verified-date", today, "--out", a.out]
    if cfg.get("old_price"):
        cmd += ["--old-price", str(cfg["old_price"])]
    rc = subprocess.call(cmd)
    if rc != 0:
        die("card generator refused (exit %d)" % rc, rc)

    if p_runner is not None:  # re-read right after rendering
        try:
            again, _ = runner_price(url)
        except Exception as e:
            os.remove(a.out)
            die("could not re-read price after render: %s" % e)
        ev["runner_after_render"] = again
        if again != price:
            os.remove(a.out)
            json.dump(ev, open(a.evidence, "w"), ensure_ascii=False, indent=1)
            die("price moved during render: %d -> %d" % (price, again))
    ev["status"] = "OK"
    json.dump(ev, open(a.evidence, "w"), ensure_ascii=False, indent=1)
    print("card ok: %s (price %d EGP, source %s, date %s)" % (a.out, price, ev["source"], today))


if __name__ == "__main__":
    main()
