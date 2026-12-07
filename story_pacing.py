"""Narration pacing for verified-real episodes (episode 60 onward).

One fixed rate across eighteen minutes is what makes narration sound read off a
page: every sentence arrives at the same speed and the ear stops believing a
person is telling the story. So the pipeline varies the rate on purpose:

  * a sentence that carries the turn of the story is spoken 20-30% slower
  * ordinary narration runs a little faster than the base rate
  * half a second of silence sits before the sentence that turns the story
  * across the whole episode the rate stays inside 120-175 words per minute,
    as a range, never as one number

Nothing here changes a word of the script: it only decides how fast each
sentence is spoken and where the silence goes.
"""
from __future__ import annotations

import re

BASE_WPM = 150          # the rate a "speed 1.0" voice produces
PEAK_WPM = 122          # the turning point: ~20-30% slower than normal
NORMAL_WPM = 170        # ordinary narration: faster than base
REVEAL_PAUSE_S = 0.5    # silence before the sentence that turns the story
WPM_MIN, WPM_MAX = 120, 175
MAX_CHUNK_CHARS = 1200

# A sentence is a turning point when it carries a death, a verdict, a loss, a
# sudden reversal or an admission. These are the moments a human storyteller
# slows down for.
PEAK_MARKERS = (
    "توفى", "توفي", "توفيت", "مات", "ماتت", "وفاة", "السرطان", "فجأة", "فجأةً",
    "فاجعة", "الحكم", "حكمت", "قضت", "المؤبد", "الإعدام", "براءة", "أُدين",
    "ادين", "اتهم", "اعترف", "تنازل", "رفض", "خسر", "خسارة", "انتحر", "قتل",
    "اختفت", "اختفى", "ضاعت", "ضاع", "تركت", "وحده", "وحدها", "آخر مرة",
    "أول مرة", "لكن", "ومع ذلك", "وفي اللحظة", "ثم انقلب", "المفاجأة",
)

SENTENCE_SPLIT = re.compile(r"(?<=[.!؟])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        for piece in SENTENCE_SPLIT.split(line):
            piece = piece.strip()
            if piece:
                out.append(piece)
    return out


def is_peak(sentence: str) -> bool:
    return any(marker in sentence for marker in PEAK_MARKERS)


def speed_for(wpm: int) -> float:
    """TTS speed multiplier relative to the voice's natural rate."""
    return round(max(0.7, min(1.25, wpm / BASE_WPM)), 2)


def plan(text: str) -> list[dict]:
    """One entry per sentence: its rate and the silence that precedes it."""
    entries: list[dict] = []
    for sentence in split_sentences(text):
        peak = is_peak(sentence)
        entries.append({
            "text": sentence,
            "wpm": PEAK_WPM if peak else NORMAL_WPM,
            "speed": speed_for(PEAK_WPM if peak else NORMAL_WPM),
            "pause_before": REVEAL_PAUSE_S if peak else 0.0,
        })
    return entries


def plan_chunks(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[dict]:
    """Group sentences into TTS calls that share one rate, keeping the pause
    that precedes a turning point."""
    chunks: list[dict] = []
    current: dict | None = None
    for entry in plan(text):
        if current is None:
            current = {"text": entry["text"], "speed": entry["speed"],
                       "pause_before": entry["pause_before"], "wpm": entry["wpm"]}
            continue
        same_rate = abs(current["speed"] - entry["speed"]) < 0.01
        fits = len(current["text"]) + len(entry["text"]) + 1 <= max_chars
        if same_rate and fits and not entry["pause_before"]:
            current["text"] = f"{current['text']} {entry['text']}"
        else:
            chunks.append(current)
            current = {"text": entry["text"], "speed": entry["speed"],
                       "pause_before": entry["pause_before"], "wpm": entry["wpm"]}
    if current:
        chunks.append(current)
    return chunks


def words(text: str) -> int:
    return len(text.split())


def episode_wpm(text: str, seconds: float) -> float:
    """Effective words per minute of the finished narration."""
    if seconds <= 0:
        return 0.0
    return round(words(text) / (seconds / 60.0), 1)


def within_window(wpm: float) -> bool:
    return WPM_MIN <= wpm <= WPM_MAX
