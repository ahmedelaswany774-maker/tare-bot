"""بوابة المشاهد: ترفض أي مقطع مش مولّد للحلقة دي تحديدًا.

المشكلة اللي وقّفت الربح إن المشاهد كانت إما ستوك متكرر (Pexels) أو رسوم ثابتة
بتتحرك بالزوم. الاتنين مش أصلاء. فالمقطع ما يتقبلش غير لو:
- مصدره مولّد (Kaggle/Wan2.2 أو Google Flow) ومسجّل في provenance.json.
- الـ prompt بصمته مطابقة لنص المشهد في خطة الحلقة.
- فيه حركة حقيقية (بوابة motion).
- مش مكرر مع مقطع تاني في نفس الحلقة.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path

ALLOWED_GENERATORS = {
    "kaggle-wan2.2-ti2v-5b",
    "kaggle-wan2.2-i2v-a14b",
    "google-flow",
}
FORBIDDEN_GENERATORS = {"pexels", "pixabay", "stock", "still", "zoompan", "kenburns"}


@dataclass
class SceneReport:
    episode: str
    verdict: str
    scenes: int
    clips: int
    problems: list = field(default_factory=list)
    detail: list = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def prompt_sha(shot: str) -> str:
    return hashlib.sha1(" ".join(shot.split()).lower().encode("utf-8")).hexdigest()[:16]


def load_plan(episode_dir: Path) -> dict:
    return json.loads((episode_dir / "scenes.json").read_text(encoding="utf-8"))


def validate_plan(episode_dir: Path) -> list[str]:
    plan = load_plan(episode_dir)
    problems = []
    scenes = plan.get("scenes") or []
    if not scenes:
        problems.append("خطة المشاهد فاضية.")
    ids = [s.get("id") for s in scenes]
    if len(set(ids)) != len(ids):
        problems.append("فيه مشاهد بمعرّفات مكررة.")
    for s in scenes:
        if not (s.get("shot") or "").strip():
            problems.append(f"{s.get('id')}: مفيش وصف مشهد.")
        if not s.get("motion_required", True):
            problems.append(f"{s.get('id')}: مشهد من غير شرط حركة — مرفوض.")
        if float(s.get("duration_s", 0)) > 20:
            problems.append(f"{s.get('id')}: مدة المشهد أكبر من 20 ثانية.")
    return problems


def validate_clips(episode_dir: Path, provenance: dict | None = None) -> SceneReport:
    episode_dir = Path(episode_dir)
    plan = load_plan(episode_dir)
    prov_path = episode_dir / "scenes" / "provenance.json"
    if provenance is None:
        provenance = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
    clips = provenance.get("clips") or {}
    problems: list[str] = []
    detail = []

    if not clips:
        problems.append("مفيش provenance للمشاهد: أي مقطع من غير مصدر مولّد مرفوض (ستوك/صورة ثابتة).")

    for s in plan.get("scenes", []):
        sid = s.get("id")
        entry = clips.get(sid)
        if not entry:
            problems.append(f"{sid}: مفيش مقطع مولّد مسجّل.")
            continue
        gen = str(entry.get("generator", "")).lower()
        if gen in FORBIDDEN_GENERATORS:
            problems.append(f"{sid}: المصدر «{gen}» ممنوع.")
        elif gen not in ALLOWED_GENERATORS:
            problems.append(f"{sid}: مصدر غير معروف «{gen}».")
        if not entry.get("seed"):
            problems.append(f"{sid}: مفيش seed — مفيش دليل توليد.")
        if entry.get("prompt_sha") != prompt_sha(s.get("shot", "")):
            problems.append(f"{sid}: بصمة الوصف مش مطابقة لخطة الحلقة.")
        f = episode_dir / "scenes" / "clips" / f"{sid}.mp4"
        if not f.exists():
            problems.append(f"{sid}: الملف مش موجود ({f.name}).")
        detail.append({"id": sid, "generator": gen, "seed": entry.get("seed"), "file": f.name})

    return SceneReport(str(plan.get("episode", episode_dir.name)),
                       "pass" if not problems else "fail",
                       len(plan.get("scenes", [])), len(clips), problems, detail)


def assert_clips_distinct(paths: list[Path], threshold: float = 6.0) -> list[str]:
    """يرفض مقاطع مبنية من نفس الصورة/المشهد: بصمة إدراكية 16×16 لأول فريم."""
    import subprocess
    import numpy as np

    problems, sigs = [], []
    for p in paths:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.5", "-i", str(p), "-frames:v", "1",
                              "-vf", "scale=16:16,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        sigs.append(np.frombuffer(raw[:256], dtype=np.uint8).astype(np.float32))
    for i in range(len(sigs)):
        for j in range(i + 1, len(sigs)):
            if float(np.abs(sigs[i] - sigs[j]).mean()) < threshold:
                problems.append(f"{paths[i].name} و{paths[j].name}: نفس المشهد تقريبًا (تكرار).")
    return problems
