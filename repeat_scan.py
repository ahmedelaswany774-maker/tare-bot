#!/usr/bin/env python3
"""Detect whether a rendered master repeats its clip set (render_video.py defect).

Why: kaggle_worker/render_video.py repeats the WHOLE clip set when the clips are
shorter than the target duration, so a 7:20 episode built from 5:10 of clips plays
its scenes twice.

The verdict is NOT correlation. Two different shots of the same room under the same
light correlate ~0.99 at 64x36 greyscale while being different pictures. The verdict
is the PIXEL DIFF at the best-matching lag:

  * a real repeat replays the same frames  -> ~0% of pixels differ by >32
  * two look-alike shots                    -> ~5%+ differ by >32

  ffmpeg -i MASTER -vf "fps=1,scale=320:180,format=gray" -f rawvideo /tmp/frames.raw
  python3 repeat_scan.py /tmp/frames.raw [--w 320 --h 180 --min-lag 20 --max-diff-pct 2.0]

Exit 0 = clean, 2 = repeat found, 1 = bad input.
"""
import argparse, sys
import numpy as np

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", help="rawvideo of greyscale frames (fps=1)")
    ap.add_argument("--w", type=int, default=320)
    ap.add_argument("--h", type=int, default=180)
    ap.add_argument("--min-lag", type=int, default=20, help="ignore lags shorter than this (seconds)")
    ap.add_argument("--max-diff-pct", type=float, default=2.0,
                    help="a lag counts as a repeat when this %% of pixels differ by >32 (2.0 separates a real replay ~0.6%% from look-alikes ~5-11%%)")
    ap.add_argument("--top", type=int, default=3, help="how many candidate lags to report")
    a = ap.parse_args()
    fsz = a.w * a.h
    fr = np.fromfile(a.raw, dtype=np.uint8)
    n = fr.size // fsz
    if n < a.min_lag * 2:
        print(f"too few frames: {n}", file=sys.stderr)
        return 1
    F = fr[: n * fsz].reshape(n, a.h, a.w)
    Fz = F.astype(np.float32)
    Fz -= Fz.mean(axis=(1, 2), keepdims=True)
    cands = []
    for T in range(a.min_lag, n // 2):
        x, y = Fz[: n - T], Fz[T:]
        den = np.sqrt((x * x).sum(axis=(1, 2)) * (y * y).sum(axis=(1, 2))) + 1e-6
        cands.append((float(((x * y).sum(axis=(1, 2)) / den).mean()), T))
    cands.sort(reverse=True)
    print(f"frames={n}s  size={a.w}x{a.h}  lags_checked={len(cands)}")
    worst = None
    for corr, T in cands[: a.top]:
        d = np.abs(F[: n - T].astype(np.int16) - F[T:].astype(np.int16))
        diff_pct = float((d > 32).mean() * 100.0)
        diff_mean = float(d.mean())
        print(f"  lag={T:4d}s  corr={corr:.4f}  diff_pct={diff_pct:6.2f}%  diff_mean={diff_mean:5.2f}")
        if worst is None or diff_pct < worst[0]:
            worst = (diff_pct, T, corr)
    diff_pct, T, corr = worst
    print(f"VERDICT: lowest diff_pct={diff_pct:.2f}% at lag={T}s (corr {corr:.4f}), threshold {a.max_diff_pct}%")
    if diff_pct <= a.max_diff_pct:
        print(f"REPEAT: the master replays the same frames every {T}s — the clip set was looped")
        return 2
    print("CLEAN: no lag replays the same frames (look-alike shots are not a repeat)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
