"""Fail loudly, before any rendering, when the supplied narration cannot be the script.

The pipeline no longer generates voice: NARRATION_AUDIO is handed to it from the
voice kernel. That makes two silent failures possible, and both used to reach the
channel:

  * the file is shorter or longer than the script can be read in;
  * a line of the script is simply not in the audio.

So this runs before the montage, on dry runs too, and exits 1 when either check
fails. The video timeline is derived from the audio length, so nothing downstream
notices a truncated file on its own.

Checks:
  1. duration window = words / WPM_MAX .. words / WPM_MIN, from story_pacing,
     widened by TOLERANCE on both sides;
  2. coverage = every spoken line must be heard in the audio (ASR), judged on the
     line's distinctive words.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "scripts" else HERE
sys.path.insert(0, str(ROOT))

from story_pacing import WPM_MAX, WPM_MIN  # noqa: E402  project pacing settings

TOLERANCE = 0.15
START_MARKER = "# النص الكامل"
END_MARKER = "# ملاحظات المونتاج"
MIN_LINE_CHARS = 0.60
ASR_MODEL = os.environ.get("NARRATION_ASR_MODEL", "small").strip() or "small"


def fail(message: str) -> None:
    print(f"::error::{message}", flush=True)
    raise SystemExit(1)


_UNITS = {1: "واحد", 2: "اثنين", 3: "ثلاثه", 4: "اربعه", 5: "خمسه", 6: "سته", 7: "سبعه",
           8: "ثمانيه", 9: "تسعه", 10: "عشره", 11: "احد عشر", 12: "اثنا عشر", 13: "ثلاثه عشر",
           14: "اربعه عشر", 15: "خمسه عشر", 16: "سته عشر", 17: "سبعه عشر", 18: "ثمانيه عشر",
           19: "تسعه عشر"}
_TENS = {20: "عشرين", 30: "ثلاثين", 40: "اربعين", 50: "خمسين", 60: "ستين", 70: "سبعين",
         80: "ثمانين", 90: "تسعين"}


def _number_to_words(number: int) -> str:
    if number < 20:
        return _UNITS.get(number, str(number))
    if number < 100:
        tens, unit = divmod(number, 10)
        return _TENS[tens * 10] if unit == 0 else f"{_UNITS[unit]} و{_TENS[tens * 10]}"
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        head = "مئه" if hundreds == 1 else f"{_UNITS[hundreds]} مئه"
        return head if rest == 0 else f"{head} و{_number_to_words(rest)}"
    if number < 10000:
        thousands, rest = divmod(number, 1000)
        head = "الف" if thousands == 1 else f"{_number_to_words(thousands)} الف"
        return head if rest == 0 else f"{head} و{_number_to_words(rest)}"
    return str(number)


def digits_to_words(text: str) -> str:
    """ASR writes numbers as digits while the script spells them out: line them up."""
    return re.sub(r"\d+", lambda m: _number_to_words(int(m.group(0))), text)


def floor_for(tokens: int) -> float:
    """A three-word line cannot carry the same tolerance as a fifty-word one."""
    if tokens <= 4:
        return 0.45
    if tokens <= 10:
        return 0.50
    return MIN_LINE_CHARS


def norm(text: str) -> str:
    text = re.sub(r"[\u064b-\u0652\u0640]", "", text)
    text = re.sub(r"[إأآ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("گ", "ك").replace("چ", "ج")
    return re.sub(r"[^\w\s]", " ", text)


def spoken_lines(script_text: str) -> list[str]:
    """Mirror story_youtube_uploader.py: exactly what the narrator is asked to read."""
    if START_MARKER not in script_text or END_MARKER not in script_text:
        fail("ملف السيناريو مفيهوش حدود النص الكامل (# النص الكامل / # ملاحظات المونتاج).")
    story = script_text.split(START_MARKER, 1)[1].split(END_MARKER, 1)[0]
    lines = []
    for line in story.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        if s.startswith("(") and s.endswith(")"):
            continue
        if re.fullmatch(r"\*\*الراوي:?\*\*", s):
            continue
        lines.append(s)
    return lines


def resolve_episode(manifest_path: Path, selector: str) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    episodes = data.get("episodes", [])
    if selector.isdigit():
        number = int(selector)
        for item in episodes:
            if item.get("episode_number") == number:
                return item
        fail(f"الحلقة {number} مش موجودة في المانيفست.")
    eligible = [
        item
        for item in sorted(episodes, key=lambda i: i.get("episode_number", 0))
        if not item.get("published")
        and not item.get("disabled")
        and item.get("upload_status") not in ("uploading", "uploaded")
    ]
    if not eligible:
        fail("مفيش حلقة مؤهلة في المانيفست.")
    return eligible[0]


def coverage(lines: list[str], transcript: str) -> list[tuple[int, float, str]]:
    """Which spoken lines are not heard in the audio.

    Character-level alignment instead of word matching: ASR mangles Arabic words
    often, but it still reproduces most of a line's letters in order. Aligning the
    whole script against the whole transcript also keeps the match one-to-one, so
    a line that is really absent cannot be covered by the same phrases elsewhere.
    """
    flat = ""
    spans: list[tuple[int, int]] = []
    for line in lines:
        text = norm(line)
        spans.append((len(flat), len(flat) + len(text)))
        flat += text + " "

    heard = norm(digits_to_words(transcript))
    matcher = difflib.SequenceMatcher(None, flat, heard, autojunk=False)
    matched = bytearray(len(flat))
    for start, _other, size in matcher.get_matching_blocks():
        matched[start : start + size] = b"\x01" * size

    missing: list[tuple[int, float, str]] = []
    for index, (start, end) in enumerate(spans, 1):
        positions = [i for i in range(start, end) if not flat[i].isspace()]
        if not positions:
            continue
        ratio = sum(matched[i] for i in positions) / len(positions)
        floor = floor_for(len(lines[index - 1].split()))
        if ratio < floor:
            missing.append((index, ratio, lines[index - 1]))
    return missing


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        fail(f"مش قادر أقرا مدة الصوت من {path}.")


def transcribe(path: Path) -> str:
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # noqa: BLE001
        fail(f"فحص التغطية محتاج faster-whisper وهو مش متاح ({exc}). الفحص بيفشل بدل ما يعدّي من غير تحقق.")
    model = WhisperModel(ASR_MODEL, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(path), language="ar", beam_size=5,
                                   word_timestamps=True)
    words, texts = [], []
    for segment in segments:
        texts.append(segment.text)
        for word in (segment.words or []):
            words.append({"w": word.word.strip(),
                          "start": round(word.start, 2),
                          "end": round(word.end, 2)})
    # الكروت بتاخد وقتها من الكلام نفسه، فبنحفظ توقيت كل كلمة للرندر.
    words_path = Path(os.environ.get("NARRATION_WORDS_PATH", "narration_words.json"))
    try:
        words_path.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        print(f"توقيت الكلمات اتحفظ في {words_path} ({len(words)} كلمة)", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ مش قادر أحفظ توقيت الكلمات: {exc}", flush=True)
    return " ".join(texts)


def main() -> None:
    audio_env = os.environ.get("NARRATION_AUDIO", "").strip()
    if not audio_env:
        fail("NARRATION_AUDIO فاضي.")
    audio = Path(audio_env)
    if not audio.is_file():
        fail(f"ملف الصوت مش موجود: {audio}")

    manifest = Path(os.environ.get("SERIES_MANIFEST_PATH", "content/series/real_stories.json"))
    selector = os.environ.get("EPISODE_NUMBER", "next").strip() or "next"
    episode = resolve_episode(manifest, selector)

    script_path = Path(episode.get("script_path", ""))
    if not script_path.is_file():
        fail(f"ملف السيناريو مش موجود: {script_path}")
    lines = spoken_lines(script_path.read_text(encoding="utf-8"))
    words = sum(len(line.split()) for line in lines)
    if not words:
        fail("النص المروي فاضي.")

    duration = probe_duration(audio)
    # words / wpm is minutes; everything below is compared in seconds
    expected_low = words / WPM_MAX * 60
    expected_high = words / WPM_MIN * 60
    floor = expected_low * (1 - TOLERANCE)
    ceiling = expected_high * (1 + TOLERANCE)

    print(f"الحلقة {episode.get('episode_number')} — {words} كلمة، {len(lines)} سطر مروي", flush=True)
    print(f"مدة الصوت: {duration / 60:.2f} دقيقة ({duration:.1f} ثانية)", flush=True)
    print(
        f"المدى المتوقع: {expected_low / 60:.2f}–{expected_high / 60:.2f} دقيقة "
        f"(±{int(TOLERANCE * 100)}% → {floor / 60:.2f}–{ceiling / 60:.2f})",
        flush=True,
    )

    problems: list[str] = []
    if duration < floor:
        problems.append(
            f"الصوت أقصر من النص: {duration / 60:.2f} دقيقة مقابل حد أدنى {floor / 60:.2f} "
            f"دقيقة ({words} كلمة على {WPM_MAX} كلمة/دقيقة)."
        )
    elif duration > ceiling:
        problems.append(
            f"الصوت أطول من النص: {duration / 60:.2f} دقيقة مقابل حد أقصى {ceiling / 60:.2f} "
            f"دقيقة ({words} كلمة على {WPM_MIN} كلمة/دقيقة)."
        )

    transcript = transcribe(audio)
    out_path = os.environ.get("NARRATION_ASR_OUT", "").strip()
    if out_path:
        Path(out_path).write_text(transcript, encoding="utf-8")

    missing = coverage(lines, transcript)
    print(f"التغطية: اتعرف على {len(norm(transcript).split())} كلمة من الصوت.", flush=True)
    for index, ratio, line in missing:
        print(f"  سطر {index}: {ratio:.2f} من الحروف — {line[:70]}", flush=True)
    if missing:
        problems.append(
            "أسطر مش مسموعة في الصوت: "
            + ", ".join(str(item[0]) for item in missing[:20])
            + (f" (+{len(missing) - 20})" if len(missing) > 20 else "")
        )

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## Narration audio check\n")
            handle.write(f"- Episode: **{episode.get('episode_number')}**\n")
            handle.write(f"- Script: **{words} words**, {len(lines)} spoken lines\n")
            handle.write(f"- Audio: **{duration / 60:.2f} min** ({duration:.1f}s)\n")
            handle.write(
                f"- Expected window: **{floor / 60:.2f}–{ceiling / 60:.2f} min** "
                f"({WPM_MIN}–{WPM_MAX} wpm ±{int(TOLERANCE * 100)}%)\n"
            )
            handle.write(f"- Lines with no matching speech: **{len(missing)}**\n")
            for index, ratio, line in missing[:20]:
                handle.write(f"  - line {index}: {ratio:.2f} — {line[:90]}\n")
            handle.write(f"- Result: **{'FAIL' if problems else 'PASS'}**\n")

    if problems:
        for problem in problems:
            print(f"::error::{problem}", flush=True)
        raise SystemExit(1)
    print("فحص الصوت عدّى: المدة في المدى، وكل سطر مسموع.", flush=True)


if __name__ == "__main__":
    main()
"""Fail loudly, before any rendering, when the supplied narration cannot be the script.

The pipeline no longer generates voice: NARRATION_AUDIO is handed to it from the
voice kernel. That makes two silent failures possible, and both used to reach the
channel:

  * the file is shorter or longer than the script can be read in;
  * a line of the script is simply not in the audio.

So this runs before the montage, on dry runs too, and exits 1 when either check
fails. The video timeline is derived from the audio length, so nothing downstream
notices a truncated file on its own.

Checks:
  1. duration window = words / WPM_MAX .. words / WPM_MIN, from story_pacing,
     widened by TOLERANCE on both sides;
  2. coverage = every spoken line must be heard in the audio (ASR), judged on the
     line's distinctive words.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "scripts" else HERE
sys.path.insert(0, str(ROOT))

from story_pacing import WPM_MAX, WPM_MIN  # noqa: E402  project pacing settings

TOLERANCE = 0.15
START_MARKER = "# النص الكامل"
END_MARKER = "# ملاحظات المونتاج"
MIN_LINE_CHARS = 0.60
ASR_MODEL = os.environ.get("NARRATION_ASR_MODEL", "small").strip() or "small"


def fail(message: str) -> None:
    print(f"::error::{message}", flush=True)
    raise SystemExit(1)


def norm(text: str) -> str:
    text = re.sub(r"[\u064b-\u0652\u0640]", "", text)
    text = re.sub(r"[إأآ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("گ", "ك").replace("چ", "ج")
    return re.sub(r"[^\w\s]", " ", text)


def spoken_lines(script_text: str) -> list[str]:
    """Mirror story_youtube_uploader.py: exactly what the narrator is asked to read."""
    if START_MARKER not in script_text or END_MARKER not in script_text:
        fail("ملف السيناريو مفيهوش حدود النص الكامل (# النص الكامل / # ملاحظات المونتاج).")
    story = script_text.split(START_MARKER, 1)[1].split(END_MARKER, 1)[0]
    lines = []
    for line in story.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        if s.startswith("(") and s.endswith(")"):
            continue
        if re.fullmatch(r"\*\*الراوي:?\*\*", s):
            continue
        lines.append(s)
    return lines


def resolve_episode(manifest_path: Path, selector: str) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    episodes = data.get("episodes", [])
    if selector.isdigit():
        number = int(selector)
        for item in episodes:
            if item.get("episode_number") == number:
                return item
        fail(f"الحلقة {number} مش موجودة في المانيفست.")
    eligible = [
        item
        for item in sorted(episodes, key=lambda i: i.get("episode_number", 0))
        if not item.get("published")
        and not item.get("disabled")
        and item.get("upload_status") not in ("uploading", "uploaded")
    ]
    if not eligible:
        fail("مفيش حلقة مؤهلة في المانيفست.")
    return eligible[0]


def coverage(lines: list[str], transcript: str) -> list[tuple[int, float, str]]:
    """Which spoken lines are not heard in the audio.

    Character-level alignment instead of word matching: ASR mangles Arabic words
    often, but it still reproduces most of a line's letters in order. Aligning the
    whole script against the whole transcript also keeps the match one-to-one, so
    a line that is really absent cannot be covered by the same phrases elsewhere.
    """
    flat = ""
    spans: list[tuple[int, int]] = []
    for line in lines:
        text = norm(line)
        spans.append((len(flat), len(flat) + len(text)))
        flat += text + " "

    heard = norm(transcript)
    matcher = difflib.SequenceMatcher(None, flat, heard, autojunk=False)
    matched = bytearray(len(flat))
    for start, _other, size in matcher.get_matching_blocks():
        matched[start : start + size] = b"\x01" * size

    missing: list[tuple[int, float, str]] = []
    for index, (start, end) in enumerate(spans, 1):
        positions = [i for i in range(start, end) if not flat[i].isspace()]
        if not positions:
            continue
        ratio = sum(matched[i] for i in positions) / len(positions)
        if ratio < MIN_LINE_CHARS:
            missing.append((index, ratio, lines[index - 1]))
    return missing


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        fail(f"مش قادر أقرا مدة الصوت من {path}.")


def transcribe(path: Path) -> str:
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # noqa: BLE001
        fail(f"فحص التغطية محتاج faster-whisper وهو مش متاح ({exc}). الفحص بيفشل بدل ما يعدّي من غير تحقق.")
    model = WhisperModel(ASR_MODEL, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(path), language="ar", beam_size=5,
                                   word_timestamps=True)
    words, texts = [], []
    for segment in segments:
        texts.append(segment.text)
        for word in (segment.words or []):
            words.append({"w": word.word.strip(),
                          "start": round(word.start, 2),
                          "end": round(word.end, 2)})
    # الكروت بتاخد وقتها من الكلام نفسه، فبنحفظ توقيت كل كلمة للرندر.
    words_path = Path(os.environ.get("NARRATION_WORDS_PATH", "narration_words.json"))
    try:
        words_path.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        print(f"توقيت الكلمات اتحفظ في {words_path} ({len(words)} كلمة)", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ مش قادر أحفظ توقيت الكلمات: {exc}", flush=True)
    return " ".join(texts)


def main() -> None:
    audio_env = os.environ.get("NARRATION_AUDIO", "").strip()
    if not audio_env:
        fail("NARRATION_AUDIO فاضي.")
    audio = Path(audio_env)
    if not audio.is_file():
        fail(f"ملف الصوت مش موجود: {audio}")

    manifest = Path(os.environ.get("SERIES_MANIFEST_PATH", "content/series/real_stories.json"))
    selector = os.environ.get("EPISODE_NUMBER", "next").strip() or "next"
    episode = resolve_episode(manifest, selector)

    script_path = Path(episode.get("script_path", ""))
    if not script_path.is_file():
        fail(f"ملف السيناريو مش موجود: {script_path}")
    lines = spoken_lines(script_path.read_text(encoding="utf-8"))
    words = sum(len(line.split()) for line in lines)
    if not words:
        fail("النص المروي فاضي.")

    duration = probe_duration(audio)
    # words / wpm is minutes; everything below is compared in seconds
    expected_low = words / WPM_MAX * 60
    expected_high = words / WPM_MIN * 60
    floor = expected_low * (1 - TOLERANCE)
    ceiling = expected_high * (1 + TOLERANCE)

    print(f"الحلقة {episode.get('episode_number')} — {words} كلمة، {len(lines)} سطر مروي", flush=True)
    print(f"مدة الصوت: {duration / 60:.2f} دقيقة ({duration:.1f} ثانية)", flush=True)
    print(
        f"المدى المتوقع: {expected_low / 60:.2f}–{expected_high / 60:.2f} دقيقة "
        f"(±{int(TOLERANCE * 100)}% → {floor / 60:.2f}–{ceiling / 60:.2f})",
        flush=True,
    )

    problems: list[str] = []
    if duration < floor:
        problems.append(
            f"الصوت أقصر من النص: {duration / 60:.2f} دقيقة مقابل حد أدنى {floor / 60:.2f} "
            f"دقيقة ({words} كلمة على {WPM_MAX} كلمة/دقيقة)."
        )
    elif duration > ceiling:
        problems.append(
            f"الصوت أطول من النص: {duration / 60:.2f} دقيقة مقابل حد أقصى {ceiling / 60:.2f} "
            f"دقيقة ({words} كلمة على {WPM_MIN} كلمة/دقيقة)."
        )

    transcript = transcribe(audio)
    out_path = os.environ.get("NARRATION_ASR_OUT", "").strip()
    if out_path:
        Path(out_path).write_text(transcript, encoding="utf-8")

    missing = coverage(lines, transcript)
    print(f"التغطية: اتعرف على {len(norm(transcript).split())} كلمة من الصوت.", flush=True)
    for index, ratio, line in missing:
        print(f"  سطر {index}: {ratio:.2f} من الحروف — {line[:70]}", flush=True)
    if missing:
        problems.append(
            "أسطر مش مسموعة في الصوت: "
            + ", ".join(str(item[0]) for item in missing[:20])
            + (f" (+{len(missing) - 20})" if len(missing) > 20 else "")
        )

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## Narration audio check\n")
            handle.write(f"- Episode: **{episode.get('episode_number')}**\n")
            handle.write(f"- Script: **{words} words**, {len(lines)} spoken lines\n")
            handle.write(f"- Audio: **{duration / 60:.2f} min** ({duration:.1f}s)\n")
            handle.write(
                f"- Expected window: **{floor / 60:.2f}–{ceiling / 60:.2f} min** "
                f"({WPM_MIN}–{WPM_MAX} wpm ±{int(TOLERANCE * 100)}%)\n"
            )
            handle.write(f"- Lines with no matching speech: **{len(missing)}**\n")
            for index, ratio, line in missing[:20]:
                handle.write(f"  - line {index}: {ratio:.2f} — {line[:90]}\n")
            handle.write(f"- Result: **{'FAIL' if problems else 'PASS'}**\n")

    if problems:
        for problem in problems:
            print(f"::error::{problem}", flush=True)
        raise SystemExit(1)
    print("فحص الصوت عدّى: المدة في المدى، وكل سطر مسموع.", flush=True)


if __name__ == "__main__":
    main()
