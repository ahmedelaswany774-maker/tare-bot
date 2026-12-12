#!/usr/bin/env python3
"""فحص حزمة الصوت الجاهزة (ES-042) قبل ما الـuploader يبنيها.

  python3 verify_wav_package.py wav/ wav/timeline.json

بيتأكد من: كل ملف فى timeline موجود · المدد معقولة · مفيش تراكب · المدة الكلية معقولة.
exit 1 لو الحزمة مش سليمة — والرفع بيقف قبل أى صوت يتولد.
"""
import json, subprocess, sys
from pathlib import Path

MAX_GAP_SECONDS = 5.0
MIN_TOTAL, MAX_TOTAL = 20.0, 8 * 60 + 30   # ٢٠ ث حد أدنى عشان حزمة تجريبية من ١٠ أسطر تعدّى

def probe(path):
    out = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                          "-of","default=nw=1:nk=1",str(path)],capture_output=True,text=True)
    if out.returncode != 0:
        return None
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None

def main():
    if len(sys.argv) < 3:
        print("usage: verify_wav_package.py <wav_dir> <timeline.json>")
        return 2
    d, tl = Path(sys.argv[1]), Path(sys.argv[2])
    problems = []
    if not d.is_dir():
        print(f"FAIL: {d} مش مجلد"); return 1
    if not tl.is_file():
        print(f"FAIL: {tl} مش موجود"); return 1
    data = json.loads(tl.read_text(encoding="utf-8"))
    lines = data.get("lines") or []
    if not lines:
        print("FAIL: timeline.json مفيهوش أسطر"); return 1
    lines.sort(key=lambda x: float(x.get("start") or 0))
    cursor = 0.0
    for i, line in enumerate(lines, 1):
        name = line.get("file") or ""
        p = d / name
        if not name or not p.is_file():
            problems.append(f"سطر {i}: الملف مش موجود ({name!r})")
            continue
        real = probe(p)
        if real is None:
            problems.append(f"سطر {i}: ffprobe فشل على {name}")
            continue
        claimed = float(line.get("duration") or 0)
        if claimed and abs(claimed - real) > 0.35:
            problems.append(f"سطر {i}: المدة فى timeline {claimed:.2f} ث لكن الحقيقية {real:.2f} ث")
        start = float(line.get("start") or 0)
        if start + 0.05 < cursor:
            problems.append(f"سطر {i}: بيبدأ عند {start:.2f} وقبل كده سطر لسه ما خلصش ({cursor:.2f})")
        if start - cursor > MAX_GAP_SECONDS:
            problems.append(f"سطر {i}: فراغ {start - cursor:.2f} ث قبل السطر (الحد {MAX_GAP_SECONDS})")
        cursor = max(cursor, start + real)
    # اسم محلى مختلف: لو استخدمنا MIN_TOTAL هنا بقى متغير محلى للدالة كلها،
    # والفرع اللى مش بيتنفّذ بيسيبها غير معرّفة → UnboundLocalError على أى حزمة عادية.
    min_total = MIN_TOTAL
    if len(sys.argv) > 3:
        min_total = float(sys.argv[3])   # اختيارى: حد أدنى مخصص للتجارب
    total = float(data.get("total_duration") or cursor)
    if not (min_total <= total <= MAX_TOTAL):
        problems.append(f"المدة الكلية {total:.1f} ث بره النطاق {min_total:.0f}-{MAX_TOTAL:.0f} ث")
    print(f"أسطر: {len(lines)} · مدة كلية: {total:.1f} ث · مجلد: {d}")
    if problems:
        for p in problems:
            print("FAIL:", p)
        return 1
    print("OK: الحزمة سليمة")
    return 0

if __name__ == "__main__":
    sys.exit(main())
