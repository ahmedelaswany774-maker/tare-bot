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
    from moviepy import ImageClip, VideoFileClip, concatenate_videoclips, AudioFileClip
except ImportError:  # moviepy 1.x
    from moviepy.editor import ImageClip, VideoFileClip, concatenate_videoclips, AudioFileClip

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

if card_files:
    cards = [ImageClip(os.path.join(HERE, f)) for f in card_files]
    cards_total = max(target_duration - clip_seconds * len(usable_clips), 1.0)
    per_card = cards_total / max(len(cards), 1)
    every = max(1, int(180 / per_card) // max(len(usable_clips), 1)) if usable_clips else 0
    print(f"كروت: {len(cards)} (مدة الكارت {per_card:.1f} ث) | مقاطع: {len(usable_clips)} كل {every} كارت في أول ٣ دقايق")

    segments = []
    ci = 0
    elapsed = 0.0
    for i, card in enumerate(cards):
        segments.append(card.with_duration(per_card))
        elapsed += per_card
        if usable_clips and ci < len(usable_clips) and elapsed < 180 and i % every == 0:
            clip = usable_clips[ci]
            segments.append(clip.with_duration(min(clip_seconds, clip.duration)))
            ci += 1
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
