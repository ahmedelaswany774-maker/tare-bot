"""Motion evidence for episode scenes.

The channel's stop reason was «محتوى عام أو متكرر». Two of the three things
that produced it were visual: stock clips reused from a library, and drawn
stills pushed through a zoom/pan filter. This module is the hard gate that
keeps both out of a rendered episode.

A scene passes only when it shows *local* motion: parts of the frame move in
different directions or at different speeds, which is what real filmed or
generated footage does. A still image under zoompan changes every block the
same way, so its block-motion spread stays flat no matter how much the frame
grows.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, asdict

import numpy as np

FRAME_W, FRAME_H = 192, 108
BLOCKS = 6  # 6x6 grid of block-motion cells


def _frames(path: str, fps: float = 4.0) -> np.ndarray:
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", path], capture_output=True, text=True, check=True).stdout)
    duration = float(probe["format"]["duration"])
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vf",
         f"fps={fps},scale={FRAME_W}:{FRAME_H},format=gray",
         "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    frame_bytes = FRAME_W * FRAME_H
    n = len(raw) // frame_bytes
    if n < 3:
        raise RuntimeError(f"تعذر قراءة فريمات كافية من {path}")
    return np.frombuffer(raw[: n * frame_bytes], dtype=np.uint8).reshape(n, FRAME_H, FRAME_W), duration


def _block_means(diff: np.ndarray) -> np.ndarray:
    h, w = diff.shape
    bh, bw = h // BLOCKS, w // BLOCKS
    out = diff[: bh * BLOCKS, : bw * BLOCKS].reshape(BLOCKS, bh, BLOCKS, bw).mean(axis=(1, 3))
    return out.ravel()


@dataclass
class MotionReport:
    path: str
    duration_s: float
    frames: int
    mean_diff: float          # average |frame(n) - frame(n-1)| over 0..255
    static_ratio: float       # share of frame pairs that barely change
    uniform_ratio: float      # share of moving pairs where every block moves alike
    local_motion_ratio: float # share of pairs with real local motion
    verdict: str              # "pass" | "static" | "camera_only"
    reason: str

    def as_dict(self):
        return asdict(self)


def analyze(path: str, fps: float = 4.0) -> MotionReport:
    frames, duration = _frames(path, fps)
    diffs, spreads, totals = [], [], []
    for a, b in zip(frames[:-1], frames[1:]):
        d = np.abs(b.astype(np.int16) - a.astype(np.int16)).astype(np.float32)
        bm = _block_means(d)
        total = float(d.mean())
        spread = float(np.percentile(bm, 90) - np.median(bm))
        diffs.append(total)
        spreads.append(spread)
        totals.append(total)

    totals = np.array(diffs)
    spreads = np.array(spreads)
    moving = totals > 0.8                     # anything above encoder noise
    static_ratio = float(1.0 - moving.mean()) if len(totals) else 1.0
    if moving.sum() == 0:
        return MotionReport(path, duration, len(frames), 0.0, 1.0, 1.0, 0.0,
                            "static", "مفيش حركة خالص: صورة ثابتة أو فريم واحد مكرر.")
    # Local motion: some blocks move much more than others.
    local = moving & (spreads > 4.0)
    # Uniform change: the whole frame changes together (zoom / pan / global fade).
    uniform = moving & (spreads <= 2.0)
    local_ratio = float(local.sum() / max(1, moving.sum()))
    uniform_ratio = float(uniform.sum() / max(1, moving.sum()))

    if local_ratio < 0.45:
        verdict = "camera_only"
        reason = (f"الحركة موحّدة على كل الفريم (زوم/بان على صورة ثابتة): "
                  f"نسبة الحركة الموضعية {local_ratio:.0%}.")
    elif static_ratio > 0.35:
        verdict = "static"
        reason = f"{static_ratio:.0%} من الفريمات مفيش فيها تغيير."
    else:
        verdict = "pass"
        reason = f"حركة موضعية في {local_ratio:.0%} من الفريمات."
    return MotionReport(path, duration, len(frames), float(totals.mean()), static_ratio,
                        uniform_ratio, local_ratio, verdict, reason)
