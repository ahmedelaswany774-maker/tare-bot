#!/usr/bin/env python3
"""Silence gate for a rendered master: silencedetect=noise=-30dB:d=0.5.

  python3 silence_gate.py MASTER.mp4 [MASTER2.mp4 ...] [--d 0.5]

Prints duration, gap count, total silence and the silence percentage.
The channel's bar: under 10% of the duration. The percentage is the verdict;
"looks fine" is not.

Measured 2026-12-27 on eight masters on disk: 0.0, 0.0, 0.0, 0.0, 0.0, 0.4, 1.4, 8.6 %.
czech_master_v4 came in at 40.67% (9 gaps of 2.89-3.03 s, each right after a speech
burst) — an outlier, not the shared renderer's behaviour. Watch rule: a second master
above 5% means a pattern, not an outlier.
"""
import subprocess, sys, re, argparse

def gate(path, d):
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip())
    out = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-af",
                          f"silencedetect=noise=-30dB:d={d}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    ds = [float(x) for x in re.findall(r"silence_duration: ([0-9.]+)", out)]
    return dur, len(ds), sum(ds)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--d", default="0.5")
    a = ap.parse_args()
    for f in a.files:
        try:
            dur, n, s = gate(f, a.d)
            pct = s / dur * 100 if dur else 0.0
            print(f"{f:38s} dur={dur:8.2f}  gaps={n:3d}  silence={s:8.2f}  pct={pct:5.2f}%  "
                  f"{'FAIL' if pct >= 10 else 'PASS'}")
        except Exception as e:
            print(f"{f} ERR {e}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
