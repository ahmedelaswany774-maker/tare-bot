#!/usr/bin/env python3
"""Detect whether a rendered master repeats its clip set (render_video.py defect).

Why: kaggle_worker/render_video.py repeats the WHOLE clip set when the clips are
shorter than the target duration, so a 7:20 episode built from 5:10 of clips plays
its scenes twice. An exact repeat shows up as near-perfect frame correlation at one
specific lag.

Method: sample one frame per second at 64x36 greyscale, then for every lag T compute
the mean Pearson correlation between frame t and frame t+T. A real repeat gives
corr >= 0.99 at that lag. Ordinary temporal adjacency gives ~0.6-0.8 at small lags
and falls off with distance, which is what a clean master looks like.

  ffmpeg -i MASTER -vf "fps=1,scale=64:36,format=gray" -f rawvideo /tmp/frames.raw
  python3 repeat_scan.py /tmp/frames.raw [--w 64 --h 36 --min-lag 20 --threshold 0.99]

Exit 0 = clean, 2 = repeat found, 1 = bad input.
"""
import argparse, sys
import numpy as np

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", help="rawvideo file of greyscale frames (fps=1)")
    ap.add_argument("--w", type=int, default=64)
    ap.add_argument("--h", type=int, default=36)
    ap.add_argument("--min-lag", type=int, default=20, help="ignore lags shorter than this (seconds)")
    ap.add_argument("--threshold", type=float, default=0.99, help="correlation that counts as a repeat")
    a = ap.parse_args()
    fsz = a.w * a.h
    fr = np.fromfile(a.raw, dtype=np.uint8)
    n = fr.size // fsz
    if n < a.min_lag * 2:
        print(f"too few frames: {n}", file=sys.stderr)
        return 1
    F = fr[: n * fsz].reshape(n, a.h, a.w).astype(np.float32)
    F -= F.mean(axis=(1, 2), keepdims=True)
    best_c, best_T = -1.0, -1
    for T in range(a.min_lag, n // 2):
        x, y = F[: n - T], F[T:]
        den = np.sqrt((x * x).sum(axis=(1, 2)) * (y * y).sum(axis=(1, 2))) + 1e-6
        c = float(((x * y).sum(axis=(1, 2)) / den).mean())
        if c > best_c:
            best_c, best_T = c, T
    print(f"frames={n}s  best_lag={best_T}s  corr={best_c:.4f}  threshold={a.threshold}")
    if best_c >= a.threshold:
        print(f"REPEAT: the master repeats itself every {best_T}s — the clip set was looped")
        return 2
    print("CLEAN: no lag reaches the repeat threshold")
    return 0

if __name__ == "__main__":
    sys.exit(main())
