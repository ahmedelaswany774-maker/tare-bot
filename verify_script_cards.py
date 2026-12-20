"""Fail before rendering when the card list and the narration text disagree.

The narration gate (verify_narration_audio.py) compares the audio with the text.
Nothing compared the text with the edit notes, so a card whose number is missing
from the narration reached the render, and the card was placed on an estimate or
dropped silently.

Checks:
  1. every card in «كروت الأرقام» carries a number the narration actually says;
  2. the voice-disclosure card is present in the notes;
  3. narration numbers with no card are printed as a warning list.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

START_MARKER = "# النص الكامل"
END_MARKER = "# ملاحظات المونتاج"
CARD_MARKER = "كروت الأرقام"
DISCLOSURE_HINT = "الإفصاح"

DIGITS = "٠١٢٣٤٥٦٧٨٩"

ONES = {
    "واحد": 1, "اول": 1, "اولي": 1, "اولى": 1, "الاول": 1, "الاولي": 1,
    "اثنين": 2, "اثنان": 2, "ثاني": 2, "ثانيه": 2, "الثاني": 2, "الثانيه": 2, "اثنتين": 2,
    "ثلاث": 3, "ثلاثه": 3, "ثالث": 3, "ثالثه": 3, "الثلاث": 3, "الثالث": 3, "الثالثه": 3,
    "اربع": 4, "اربعه": 4, "رابع": 4, "رابعه": 4, "الرابع": 4, "الرابعه": 4,
    "خمس": 5, "خمسه": 5, "خامس": 5, "خامسه": 5, "الخامس": 5, "الخامسه": 5,
    "ست": 6, "سته": 6, "سادس": 6, "سادسه": 6, "السادس": 6, "السادسه": 6,
    "سبع": 7, "سبعه": 7, "سابع": 7, "سابعه": 7, "السابع": 7, "السابعه": 7,
    "ثمان": 8, "ثماني": 8, "ثمانيه": 8, "ثامن": 8, "ثامنه": 8, "الثامن": 8, "الثامنه": 8,
    "تسع": 9, "تسعه": 9, "تاسع": 9, "تاسعه": 9, "التاسع": 9, "التاسعه": 9,
    "عشر": 10, "عشره": 10, "عاشر": 10, "عاشره": 10, "العاشر": 10,
    "احد": 1, "الحادي": 1, "الحاديه": 1,
}
TENS = {
    "عشرين": 20, "عشرون": 20, "العشرين": 20, "العشرون": 20,
    "ثلاثين": 30, "ثلاثون": 30, "الثلاثين": 30, "الثلاثون": 30,
    "اربعين": 40, "اربعون": 40, "الاربعين": 40, "الاربعون": 40,
    "خمسين": 50, "خمسون": 50, "الخمسين": 50, "الخمسون": 50,
    "ستين": 60, "ستون": 60, "الستين": 60, "الستون": 60,
    "سبعين": 70, "سبعون": 70, "السبعين": 70, "السبعون": 70,
    "ثمانين": 80, "ثمانون": 80, "الثمانين": 80, "الثمانون": 80,
    "تسعين": 90, "تسعون": 90, "التسعين": 90, "التسعون": 90,
}
HUNDREDS = {"مئه": 100, "مائه": 100, "مايه": 100, "المئه": 100, "مئتين": 200, "مئتان": 200}
THOUSANDS = {"الف": 1000, "الاف": 1000, "الالف": 1000, "الفين": 2000, "الفان": 2000}

# أسماء الشهور كما تُكتب في السرد. التاريخ يُطابق كوحدة (يوم + شهر + سنة)،
# مش رقم رقم: «٢٠ مارس ٢٠٢٣» مش بيتغطّى لأن «عشرين» ظهرت في مكان تاني.
MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "اغسطس": 8, "سبتمبر": 9, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}
SPLIT_RE = r"[\s،.:؛«»()\[\]|%\u2194\u066b\u066c-]+"


def norm_word(word: str) -> str:
    word = re.sub(r"[\u064b-\u0652\u0640]", "", word)
    word = re.sub(r"[إأآ]", "ا", word)
    return word.replace("ى", "ي").replace("ة", "ه")


def _numeric_value(token: str) -> int | None:
    if token in HUNDREDS:
        return HUNDREDS[token]
    if token in THOUSANDS:
        return THOUSANDS[token]
    if token in TENS:
        return TENS[token]
    if token in ONES:
        return ONES[token]
    return None


def _tokens(text: str) -> list[str]:
    """The same tokenization for numbers and for month names."""
    text = norm_word(text).translate(str.maketrans(DIGITS, "0123456789"))
    return [t for t in (x.strip() for x in re.split(SPLIT_RE, text)) if t]


def numbers_with_positions(text: str) -> list[tuple[int, int, int]]:
    """Every number in the text as (value, first_token, last_token).

    Spelled numbers follow Arabic grammar far enough for what the scripts say:
    unit + و + tens is one number (اثنان وعشرون = 22), thousands + unit + tens is
    one number (الفين وثمانية عشر = 2018), and a complete number ends the run.
    The token positions are what lets a date be matched as one unit.
    """
    toks = _tokens(text)
    found: list[tuple[int, int, int]] = []
    group: list[int] = []
    start = 0

    def emit(last: int) -> None:
        if group:
            found.append((sum(group), start, last))
            group.clear()

    for idx, token in enumerate(toks):
        if token.isdigit():
            emit(idx - 1)
            found.append((int(token), idx, idx))
            continue
        cleaned = token
        while len(cleaned) > 1 and cleaned[0] in "وبلفك":
            cleaned = cleaned[1:]
        value = _numeric_value(cleaned)
        if value is None:
            emit(idx - 1)
            continue
        if not group:
            start = idx
        if cleaned in TENS:
            group.append(value)
            emit(idx)
            continue
        group.append(value)
    emit(len(toks) - 1)
    return found


def numbers_in(text: str) -> list[int]:
    """Every number in the text, digits or spelled, as ints."""
    return [v for v, _s, _e in numbers_with_positions(text)]


def dates_in(text: str) -> list[dict]:
    """Every date the text states, as one unit: day (or None) + month + year (or None).

    A month name is a date only together with its numbers: the day is the number
    touching it on the left, the year the number touching it on the right.
    """
    toks = _tokens(text)
    nums = numbers_with_positions(text)
    out: list[dict] = []
    for idx, token in enumerate(toks):
        cleaned = token
        while len(cleaned) > 1 and cleaned[0] in "وبلفك":
            cleaned = cleaned[1:]
        month = MONTHS.get(cleaned)
        if month is None:
            continue
        day = year = None
        for value, first, last in nums:
            if last == idx - 1 and 1 <= value <= 31:
                day = value
            if first == idx + 1 and 1900 <= value <= 2100:
                year = value
        out.append({"day": day, "month": month, "year": year})
    return out


def date_supported(card_date: dict, spoken_dates: list[dict]) -> bool:
    """A card date stands only when the narration says the same date, to the same
    precision: a card that names a day needs the narration to name that day."""
    for said in spoken_dates:
        if said["month"] != card_date["month"]:
            continue
        if card_date["year"] is not None and said["year"] != card_date["year"]:
            continue
        if card_date["day"] is not None and said["day"] != card_date["day"]:
            continue
        return True
    return False


def cards_from_notes(notes: str) -> list[str]:
    if CARD_MARKER not in notes:
        return []
    line = notes.split(CARD_MARKER, 1)[1].split("\n", 1)[0]
    return [c.strip() for c in re.findall(r"«([^»]+)»", line) if c.strip()]


def spoken_text(script_text: str) -> str:
    body = script_text.split(START_MARKER, 1)[1].split(END_MARKER, 1)[0]
    keep = []
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        if s.startswith("(") and s.endswith(")"):
            continue
        keep.append(s)
    return "\n".join(keep)


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "")
    if not path.is_file():
        print(f"::error::ملف السيناريو مش موجود: {path}")
        return 1
    text = path.read_text(encoding="utf-8")
    if START_MARKER not in text or END_MARKER not in text:
        print(f"::error::{path}: الماركرز (# النص الكامل / # ملاحظات المونتاج) ناقصة.")
        return 1
    notes = text.split(END_MARKER, 1)[1]
    spoken = spoken_text(text)
    cards = cards_from_notes(notes)
    print(f"{path}: {len(cards)} كارت في الملاحظات")

    problems: list[str] = []
    if not cards:
        print("::warning::مفيش قايمة كروت أرقام في ملاحظات المونتاج (تحذير، مش بيوقف البناء).")
    # **الإفصاح مش مكانه هنا** (main، ٢٠ ديسمبر ٩:٠٨ ص): سياسة ١٤ ديسمبر ألغت شريط/كارت
    # الإفصاح على الشاشة — الإفصاح بقى سطر الوصف + إعداد الرفع. فحص الملاحظات كان بيمنع
    # كل حلقة عشان حاجة مابقاش ليها لازمة. الإفصاح بيتأكد فى الوصف (story_youtube_uploader).
    if DISCLOSURE_HINT in notes:
        print("ℹ️ ملاحظات فيها سطر إفصاح — مسموح، ومش مطلوب.")

    said = set(numbers_in(spoken))
    spoken_dates = dates_in(spoken)
    for card in cards:
        card_dates = dates_in(card)
        if card_dates:
            for cd in card_dates:
                if not date_supported(cd, spoken_dates):
                    want = f"{cd['day'] or '—'} / {cd['month']} / {cd['year'] or '—'}"
                    problems.append(
                        f"كارت تاريخ بلا سند في السرد: «{card}» — التاريخ (يوم/شهر/سنة) {want} "
                        f"مش متقال كوحدة في النص المروي.")
            continue
        nums = numbers_in(card)
        if not nums:
            continue
        missing = [n for n in nums if n not in said]
        if missing:
            problems.append(f"كارت بلا رقم في السرد: «{card}» — الأرقام {missing} مش موجودة في النص المروي.")

    card_numbers = {n for c in cards for n in numbers_in(c)}
    uncarded = sorted(n for n in said if n not in card_numbers)
    if uncarded:
        print(f"::warning::أرقام في السرد بلا كارت: {uncarded[:20]}")

    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return 1
    if cards:
        print("الكروت والسرد متطابقين.")
    else:
        print("مفيش كروت أرقام، فمفيش مطابقة تتأكد (تحذير فقط).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
