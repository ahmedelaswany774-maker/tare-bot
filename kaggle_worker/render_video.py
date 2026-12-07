"""
Kaggle worker: renders the final story video from text cards + pre-fetched clips + audio.

Inputs (all in this directory):
  - story.mp3
  - card_000.png, card_001.png, ... (in order; the number cards from the script notes)
  - clip_00.mp4, clip_01.mp4, ... (in order)
  - manifest.json: {"target_duration": <seconds>}

Timeline: the cards carry the episode, one card at a time; the stock clips run in
the first three minutes only. If no cards were supplied it falls back to looping
the clips, which is what this worker used to do.
"""

import json
import os

try:
    from moviepy import (ImageClip, VideoFileClip, ColorClip, concatenate_videoclips,
                     AudioFileClip)
except ImportError:  # moviepy 1.x
    from moviepy.editor import (ImageClip, VideoFileClip, ColorClip, concatenate_videoclips,
                            AudioFileClip)

HERE = os.path.dirname(os.path.abspath(__file__))

with open(os.path.join(HERE, "manifest.json"), "r", encoding="utf-8") as f:
    manifest = json.load(f)
target_duration = float(manifest["target_duration"])

card_files = sorted(
    f for f in os.listdir(HERE) if f.startswith("card_") and f.endswith(".png")
)
clip_files = sorted(
    f for f in os.listdir(HERE) if f.startswith("clip_") and f.endswith(".mp4")
)
print(f"وجدت {len(card_files)} كارت و{len(clip_files)} كليب")

audio_clip = AudioFileClip(os.path.join(HERE, "story.mp3"))
clip_seconds = 6.0
usable_clips = [VideoFileClip(os.path.join(HERE, f)).resized(width=1280) for f in clip_files[:5]]
cards_meta = manifest.get("cards") or []


def _subclip(clip, start, end):
    try:
        return clip.subclipped(start, end)
    except AttributeError:  # moviepy 1.x
        return clip.subclip(start, end)


def _fill(need: float):
    """Footage between two cards: the stock clips run in order and loop."""
    parts, total, k = [], 0.0, 0
    while total < need - 1e-3:
        take = need - total
        if usable_clips:
            clip = usable_clips[k % len(usable_clips)]
            take = min(clip.duration, take)
            parts.append(_subclip(clip, 0, take))
        else:
            parts.append(ColorClip((1280, 720), color=(4, 8, 13)).with_duration(take))
        total += take
        k += 1
    return concatenate_videoclips(parts, method="chain")


if cards_meta:
    cards_meta = sorted(cards_meta, key=lambda item: float(item["start"]))
    covered = sum(float(item["duration"]) for item in cards_meta)
    print(f"كروت: {len(cards_meta)} على التايم لاين، تغطية {covered:.0f} ث "
          f"({covered / max(target_duration, 1) * 100:.0f}%) | مقاطع: {len(usable_clips)}")
    segments, cursor = [], 0.0
    for item in cards_meta:
        start, duration = float(item["start"]), float(item["duration"])
        if start > cursor + 0.05:
            segments.append(_fill(start - cursor))
        segments.append(ImageClip(os.path.join(HERE, item["file"])).with_duration(duration))
        cursor = start + duration
    if cursor < target_duration:
        segments.append(_fill(target_duration - cursor))
    final_video = concatenate_videoclips(segments, method="chain")
elif card_files:
    print("⚠️ الكروت موجودة بس مفيش تايم لاين — كارت ورا كارت من غير صوت متزامن")
    segments = []
    per_card = max((target_duration - clip_seconds * len(usable_clips)) / len(card_files), 1.0)
    for i, name in enumerate(card_files):
        segments.append(ImageClip(os.path.join(HERE, name)).with_duration(per_card))
        if usable_clips and i < len(usable_clips):
            segments.append(_subclip(usable_clips[i], 0, min(clip_seconds, usable_clips[i].duration)))
    final_video = concatenate_videoclips(segments, method="chain")
else:
    print("⚠️ مفيش كروت — الرندر هيكون ستوك متكرر زي الأول")
    final_video = concatenate_videoclips(usable_clips, method="chain")
    loops_needed = int(target_duration / max(final_video.duration, 1)) + 1
    if loops_needed > 1:
        final_video = concatenate_videoclips([final_video] * loops_needed, method="chain")

final_video = final_video.subclipped(0, target_duration)
final_video = final_video.with_audio(audio_clip)

final_video.write_videofile(
    os.path.join(HERE, "story.mp4"),
    codec="libx264",
    audio_codec="aac",
    fps=24,
    preset="veryfast",
)
print("خلص الرندر على كاجل")
