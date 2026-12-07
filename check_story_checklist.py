#!/usr/bin/env python3
"""فحص تحذيري لسكربت الحلقة (لا يفشّل التشغيل).

يطبع ::warning:: لكل بند من checklist السكربتات اللي مش متحقق،
ويعمل exit 0 دايمًا. المصدر: docs/story-script-checklist.md
"""
import json
import re
import sys
from pathlib import Path

WARN = "::warning::"


def pick_script() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    manifest = Path("content/series/real_stories.json")
    if not manifest.is_file():
        return ""
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for ep in sorted(data.get("episodes", []), key=lambda x: x.get("episode_number", 0)):
        if ep.get("published") or ep.get("disabled"):
            continue
        path = ep.get("script_path", "")
        if path and Path(path).is_file():
            return path
    return ""


def main() -> int:
    path = pick_script()
    if not path or not Path(path).is_file():
        print(f"{WARN}مفيش سكربت قابل للفحص (مسار فاضي أو مش موجود).")
        return 0
    text = Path(path).read_text(encoding="utf-8")
    if "# النص الكامل" not in text or "# ملاحظات المونتاج" not in text:
        print(f"{WARN}{path}: الماركرز ناقصة.")
        return 0
    body = text.split("# النص الكامل", 1)[1].split("# ملاحظات المونتاج", 1)[0]
    notes = text.split("# ملاحظات المونتاج", 1)[1]

    words = len(body.split())
    if not 1500 <= words <= 1800:
        print(f"{WARN}{path}: الطول {words} كلمة، المستهدف 1500-1800.")

    digits = re.findall(r"[0-9٠-٩]", body)
    if digits:
        print(f"{WARN}{path}: فيه أرقام في جسم السرد: {''.join(digits[:20])}")

    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()][3:]
    waw = [p[:40] for p in paragraphs if p.startswith("و")]
    if waw:
        print(f"{WARN}{path}: {len(waw)} فقرة تبدأ بـ«و». مثال: {waw[0]}")

    if "كروت" not in notes:
        print(f"{WARN}{path}: مفيش قايمة كروت في ملاحظات المونتاج.")
    if "الإفصاح" not in notes:
        print(f"{WARN}{path}: سطر كارت الإفصاح الصوتي مش موجود.")
    if not re.search(r"https?://", notes):
        print(f"{WARN}{path}: مفيش لينكات مصادر في الملاحظات.")

    print(f"checklist: {path} — {words} كلمة، {len(paragraphs)} فقرة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
