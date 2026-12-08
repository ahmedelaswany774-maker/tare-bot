"""ينفّذ حلقة أصلية من الأول للآخر، وبوابات الأصالة والحركة بتوقف أي حلقة ناقصة.

الاستخدام:
    python -m original_line.build --episode content/original/ep-001 --stage gates
    python -m original_line.build --episode content/original/ep-001 --stage tts
    python -m original_line.build --episode content/original/ep-001 --stage assemble
    python -m original_line.build --episode content/original/ep-001 --stage upload --privacy unlisted

كل مرحلة بتحفظ تقريرها في build/gates.json، والنشر ممنوع قبل pass على البوابتين.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import requests

from . import motion, originality
from . import scenes as scenes_mod

FISH_URL = "https://api.fish.audio/v1/tts"
MAX_CHARS = 700
FPS = 25


# ---------------------------------------------------------------- helpers
def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def duration_of(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "csv=p=0", str(path)]).stdout.strip()
    return float(out)


def scene_narration(script_text: str, start: int, end: int) -> str:
    lines = originality.spoken_lines(script_text)
    return " ".join(lines[start:end + 1])


# ---------------------------------------------------------------- TTS
def _chunks(text: str) -> list[str]:
    parts, cur = [], ""
    for sentence in re.split(r"(?<=[.!؟?…])\s+", text):
        if cur and len(cur) + len(sentence) > MAX_CHARS:
            parts.append(cur)
            cur = sentence
        else:
            cur = (cur + " " + sentence).strip()
    if cur:
        parts.append(cur)
    return parts


def fish_tts(text: str, out: Path, voice_id: str, api_key: str) -> None:
    for attempt in range(6):
        try:
            r = requests.post(FISH_URL,
                              headers={"Authorization": "Bearer " + api_key,
                                       "Content-Type": "application/json"},
                              json={"text": text, "reference_id": voice_id, "format": "mp3"},
                              timeout=180)
            r.raise_for_status()
            out.write_bytes(r.content)
            if out.stat().st_size > 500:
                return
        except Exception as exc:  # noqa: BLE001
            print(f"fish retry {attempt}: {str(exc)[:120]}")
        import time
        time.sleep(3 + 3 * attempt)
    raise RuntimeError(f"فشل توليد الصوت لـ {out.name}")


def stage_tts(episode_dir: Path) -> list[dict]:
    backend = os.getenv("TTS_BACKEND", "fish").lower()
    if backend != "fish":
        raise SystemExit(f"❌ محرك الصوت «{backend}» ممنوع: الحلقة لازم بصوت أحمد المنسوخ (fish).")
    voice_id = os.getenv("FISH_VOICE_ID", "").strip()
    api_key = os.getenv("FISH_API_KEY", "").strip()
    if not voice_id or not api_key:
        raise SystemExit("❌ FISH_VOICE_ID/FISH_API_KEY مش مضبوطين: مفيش صوت منسوخ = مفيش حلقة.")

    plan = scenes_mod.load_plan(episode_dir)
    script = (episode_dir / "script.md").read_text(encoding="utf-8")
    audio_dir = episode_dir / "build" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for scene in plan["scenes"]:
        text = scene_narration(script, scene["line_start"], scene["line_end"])
        if not text.strip():
            raise SystemExit(f"❌ {scene['id']}: مفيش نص.")
        chunks = _chunks(text)
        files = []
        for i, chunk in enumerate(chunks):
            f = audio_dir / f"{scene['id']}_{i:02d}.mp3"
            if not f.exists() or f.stat().st_size < 500:
                fish_tts(chunk, f, voice_id, api_key)
            files.append(f)
        listing = audio_dir / f"{scene['id']}.txt"
        listing.write_text("".join(f"file '{f.resolve()}'\n" for f in files), encoding="utf-8")
        out = audio_dir / f"{scene['id']}.wav"
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", str(listing), "-ar", "44100", "-ac", "1", str(out)])
        rows.append({"id": scene["id"], "audio": str(out), "duration": duration_of(out)})
    return rows


# ---------------------------------------------------------------- assemble
def stage_assemble(episode_dir: Path) -> dict:
    plan = scenes_mod.load_plan(episode_dir)
    build = episode_dir / "build"
    audio = json.loads((build / "audio_manifest.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in audio}

    parts, scene_reports = [], []
    for scene in plan["scenes"]:
        sid = scene["id"]
        # المشهد ممكن يتغطى بمقطع واحد أو بأكثر (sub_shots) لو المولّد بيطلع
        # مقاطع أقصر من مدة الكلام. المهم إن مجموع المقاطع يغطي الكلام من غير لوب.
        clips = [episode_dir / "scenes" / "clips" / f"{sid}{sfx}.mp4"
                 for sfx in ([""] if not scene.get("sub_shots") else
                             [f"_{i + 1:02d}" for i in range(len(scene["sub_shots"]))])]
        missing = [c.name for c in clips if not c.exists()]
        if missing:
            raise SystemExit(f"❌ {sid}: مقاطع ناقصة: {', '.join(missing)}")
        need = by_id[sid]["duration"]
        have = sum(duration_of(c) for c in clips)
        if have + 0.25 < need:
            raise SystemExit(f"❌ {sid}: المقاطع {have:.1f} ث أقصر من الكلام {need:.1f} ث. "
                             "مفيش لوب ولا تمديد: ولّد مقاطع أطول أو زوّد sub_shots.")
        out = build / f"{sid}.mp4"
        if len(clips) == 1:
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clips[0]),
                 "-t", f"{need:.2f}", "-vf", f"scale=1280:720:force_original_aspect_ratio=increase,"
                 f"crop=1280:720,fps={FPS},format=yuv420p",
                 "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(out)])
        else:
            sub = []
            for i, c in enumerate(clips):
                piece = build / f"{sid}_{i:02d}.mp4"
                run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(c),
                     "-vf", f"scale=1280:720:force_original_aspect_ratio=increase,"
                     f"crop=1280:720,fps={FPS},format=yuv420p",
                     "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(piece)])
                sub.append(piece)
            lst = build / f"{sid}_sub.txt"
            lst.write_text("".join(f"file '{p.resolve()}'\n" for p in sub), encoding="utf-8")
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", str(lst), "-t", f"{need:.2f}", "-c", "copy", str(out)])
        parts.append(out)
        scene_reports.append({"id": sid, "clips": len(clips), "clip_s": round(have, 2),
                              "narration_s": round(need, 2)})

    listing = build / "video.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    silent = build / "video_silent.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(listing), "-c", "copy", str(silent)])

    full_audio = build / "narration.wav"
    alisting = build / "audio.txt"
    alisting.write_text("".join(f"file '{Path(by_id[s['id']]['audio']).resolve()}'\n" for s in plan["scenes"]),
                        encoding="utf-8")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(alisting), "-ar", "44100", "-ac", "1", str(full_audio)])

    master = build / "episode.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(full_audio),
         "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", str(master)])
    return {"master": str(master), "duration": duration_of(master), "scenes": scene_reports}


# ---------------------------------------------------------------- gates
def gate_episode(episode_dir: Path) -> dict:
    report: dict = {"episode": episode_dir.name}

    orig = originality.check(episode_dir, episode_dir.parents[2])
    plan_problems = scenes_mod.validate_plan(episode_dir)
    clip_report = scenes_mod.validate_clips(episode_dir)
    report["originality"] = orig.as_dict()
    report["scene_plan"] = {"verdict": "pass" if not plan_problems else "fail", "problems": plan_problems}
    report["scene_clips"] = clip_report.as_dict()

    clip_dir = episode_dir / "scenes" / "clips"
    motion_reports, motion_problems = [], []
    if clip_dir.exists():
        clips = sorted(clip_dir.glob("*.mp4"))
        for c in clips:
            r = motion.analyze(str(c))
            motion_reports.append(r.as_dict())
            if r.verdict != "pass":
                motion_problems.append(f"{c.name}: {r.reason}")
        if clips:
            motion_problems += scenes_mod.assert_clips_distinct(clips)
    report["motion"] = {"verdict": "pass" if not motion_problems else "fail",
                        "problems": motion_problems,
                        "scenes": motion_reports}

    ok = (orig.verdict == "pass" and not plan_problems and clip_report.verdict == "pass"
          and not motion_problems)
    report["verdict"] = "pass" if ok else "fail"
    (episode_dir / "build").mkdir(exist_ok=True)
    (episode_dir / "build" / "gates.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


# ---------------------------------------------------------------- upload
def stage_upload(episode_dir: Path, privacy: str) -> dict:
    gates = json.loads((episode_dir / "build" / "gates.json").read_text(encoding="utf-8"))
    if gates.get("verdict") != "pass":
        raise SystemExit("❌ البوابات مش ناجحة: النشر ممنوع.")
    meta = json.loads((episode_dir / "meta.json").read_text(encoding="utf-8"))
    master = episode_dir / "build" / "episode.mp4"
    if os.getenv("DRY_RUN", "").lower() in {"1", "true", "yes"}:
        return {"dry_run": True, "master": str(master)}

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build as yt_build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials.from_authorized_user_info(json.loads(os.environ["YT_TOKEN_JSON"]))
    yt = yt_build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {"title": meta["title"][:100], "description": meta["description"],
                    "tags": ["قصص واقعية", "رواية عراقية", "حكايات", "قصة أصلية"],
                    "categoryId": "24", "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(master), chunksize=-1, resumable=True, mimetype="video/mp4")
    resp = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    return {"video_id": resp.get("id"), "url": f"https://youtube.com/watch?v={resp.get('id')}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", required=True)
    ap.add_argument("--stage", required=True, choices=["gates", "tts", "assemble", "upload", "all"])
    ap.add_argument("--privacy", default="private")
    args = ap.parse_args(argv)
    episode_dir = Path(args.episode).resolve()

    if args.stage in ("gates", "all"):
        report = gate_episode(episode_dir)
        print(json.dumps({"verdict": report["verdict"],
                          "originality": report["originality"]["problems"],
                          "clips": report["scene_clips"]["problems"],
                          "motion": report["motion"]["problems"]}, ensure_ascii=False, indent=1))
        if report["verdict"] != "pass" and args.stage == "gates":
            return 2
    if args.stage in ("tts", "all"):
        rows = stage_tts(episode_dir)
        (episode_dir / "build").mkdir(exist_ok=True)
        (episode_dir / "build" / "audio_manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"audio_scenes": len(rows),
                          "total_s": round(sum(r["duration"] for r in rows), 1)}, ensure_ascii=False))
    if args.stage in ("assemble", "all"):
        print(json.dumps(stage_assemble(episode_dir), ensure_ascii=False))
    if args.stage in ("upload", "all"):
        print(json.dumps(stage_upload(episode_dir, args.privacy), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
