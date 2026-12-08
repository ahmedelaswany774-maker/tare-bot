"""بوابة الأصالة: ترفض أي حلقة مش مكتوبة للقناة من الأول.

سبب إيقاف الربح كان «محتوى عام أو متكرر». النص المجمّع من مصادر (خبر، رواية،
فيديو تاني) هو نص متكرر حتى لو الصياغة اتغيرت، فالبوابة بتفحص:
- نوع المحتوى في الميتاداتا + إقرار الأصالة.
- علامات التجميع من مصادر (روابط، «نقلاً عن»، «المصادر»).
- إعادة الاستخدام من حلقات سابقة (تشابه شرائح 10 كلمات مع كل نصوص الريبو).
- اللهجة (عراقي لقصص واقعيه) وطول النص.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

SHINGLE = 10
MAX_CORPUS_OVERLAP = 0.06

SOURCE_MARKERS = [
    "نقلاً عن", "نقلا عن", "وفق ما نشر", "وفقاً لـ", "وفقا لـ", "المصدر:",
    "المصادر:", "بحسب ما نشر", "كما ورد في", "موقع ", "http://", "https://",
    "رويترز", "بي بي سي", "فرانس برس", "ويكيبيديا",
]
IRAQI_MARKERS = ["هواية", "كلش", "هسه", "شلون", "ماكو", "أكو", "چان", "گال", "گلت",
                 "هذني", "هذا", "شنو", "وين", "دي", "إله", "ما عرفت", "حچى", "حچيت"]
# علامات مصرية خالصة. «اللي» و«مش» و«دي» و«ده» و«إحنا» و«عشان» و«بص» مش هنا
# لأن العراقي بيستخدمهم كمان، فوجودهم مش دليل على لهجة مصرية.
EGYPTIAN_MARKERS = ["خالص", "بتاع", "أوي", "قوي", "عايز", "عاوز", "كمان",
                    "حاجة", "بتاعة", "عشان كده"]


@dataclass
class OriginalityReport:
    episode: str
    verdict: str                       # pass | fail
    word_count: int
    iraqi_markers: int
    egyptian_markers: int
    corpus_overlap: float
    problems: list = field(default_factory=list)
    checks: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


def spoken_lines(script_text: str) -> list[str]:
    body = script_text.split("# النص الكامل", 1)[1].split("# ملاحظات المونتاج", 1)[0]
    out = []
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("**") or s == "---":
            continue
        if s.startswith("(") and s.endswith(")"):
            continue
        out.append(s)
    return out


def _count(text: str, word: str) -> int:
    """عدّ بكلمة كاملة، عشان «ده» ما تتحسبش جوه «مده» أو «شهده»."""
    return len(re.findall(r"(?<![\w\u0600-\u06FF])" + re.escape(word) + r"(?![\w\u0600-\u06FF])", text))


def _shingles(words: list[str], n: int = SHINGLE) -> set[tuple]:
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def _corpus_files(root: Path, skip: Path) -> list[Path]:
    files = []
    for pattern in ("content/drafts/**/*.md", "content/original/**/script.md", "audiobook/*.txt"):
        for p in root.glob(pattern):
            if p.resolve() != skip.resolve() and p.is_file():
                files.append(p)
    return files


def check(episode_dir: Path, root: Path | None = None) -> OriginalityReport:
    episode_dir = Path(episode_dir)
    root = Path(root or episode_dir.parents[2])
    meta = json.loads((episode_dir / "meta.json").read_text(encoding="utf-8"))
    script = (episode_dir / "script.md").read_text(encoding="utf-8")
    lines = spoken_lines(script)
    words = " ".join(lines).split()

    problems: list[str] = []
    checks: dict = {}

    # 1) نوع المحتوى وإقرار الأصالة
    checks["content_type"] = meta.get("content_type")
    if meta.get("content_type") != "original_story":
        problems.append(f"نوع المحتوى «{meta.get('content_type')}» مش original_story.")
    for banned in ("sources", "verified_facts"):
        if banned in meta:
            problems.append(f"الميتاداتا فيها «{banned}» — ده مسار المحتوى المجمّع، مرفوض.")
    originality = meta.get("originality") or {}
    checks["originality"] = originality
    if not originality.get("written_for_channel"):
        problems.append("مفيش إقرار إن النص مكتوب للقناة.")
    if originality.get("derived_from"):
        problems.append("الميتاداتا بتقول النص مشتق من مصدر: " + ", ".join(map(str, originality["derived_from"])))
    if len(str(originality.get("attestation", "")).split()) < 8:
        problems.append("إقرار الأصالة قصير أو ناقص.")

    # 2) علامات التجميع من مصادر
    hits = [m for m in SOURCE_MARKERS if m in script]
    checks["source_markers"] = hits
    if hits:
        problems.append("النص فيه علامات نقل من مصادر: " + ", ".join(hits))

    # 3) الطول
    checks["words"] = len(words)
    if not 600 <= len(words) <= 1500:
        problems.append(f"عدد الكلمات {len(words)} خارج مدى الحلقة (600–1500 كلمة = 6–8 دقايق).")

    # 4) اللهجة
    spoken_text = " ".join(lines)
    iraqi = sum(_count(spoken_text, m) for m in IRAQI_MARKERS) + sum(spoken_text.count(c) for c in "گچپژ")
    egy = sum(_count(spoken_text, m) for m in EGYPTIAN_MARKERS)
    checks["iraqi_markers"] = iraqi
    checks["egyptian_markers"] = egy
    if iraqi < 15:
        problems.append(f"علامات اللهجة العراقية قليلة ({iraqi}) — النص مش عراقي واضح.")
    if egy > 6:
        problems.append(f"علامات لهجة مصرية ({egy}) في حلقة المفروض عراقية.")

    # 5) إعادة الاستخدام من حلقات سابقة
    mine = _shingles(words)
    corpus: set[tuple] = set()
    for p in _corpus_files(root, episode_dir / "script.md"):
        try:
            corpus |= _shingles(p.read_text(encoding="utf-8").split())
        except Exception:
            continue
    overlap = len(mine & corpus) / max(1, len(mine))
    checks["corpus_files"] = len(_corpus_files(root, episode_dir / "script.md"))
    checks["corpus_overlap"] = round(overlap, 4)
    if overlap > MAX_CORPUS_OVERLAP:
        problems.append(f"تشابه {overlap:.1%} مع نصوص موجودة في الريبو (الحد {MAX_CORPUS_OVERLAP:.0%}).")

    return OriginalityReport(
        episode=str(meta.get("episode_id", episode_dir.name)),
        verdict="pass" if not problems else "fail",
        word_count=len(words), iraqi_markers=iraqi, egyptian_markers=egy,
        corpus_overlap=round(overlap, 4), problems=problems, checks=checks)
