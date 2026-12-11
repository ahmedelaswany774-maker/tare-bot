#!/usr/bin/env python3
"""بوابة أهلية الحلقة — قصص واقعيه.

  python3 verify_episode.py                      # كل الحلقات غير المنشورة
  python3 verify_episode.py --episode 59 62      # حلقات بعينها
  python3 verify_episode.py --manifest content/series/real_stories.json

بتقرا نفس القواعد اللى البايبلاين بيطبّقها (preflight + load_episode) وبتزيد عليها
قواعد تحريرية اتقررت عند المالك: مصدرين مستقلين، واسم الكاتب، وتاريخ آخر تحديث للنص.
exit 0 = كل اللى اتعرض عليها مؤهل. exit 1 = فيه رفض (وبيطبع السبب لكل واحدة).
"""
import argparse, json, sys
from pathlib import Path

MIN_WORDS = 2400          # حد الـpreflight فى story-bot.yml
TARGET_WORDS = 3800       # STORY_TARGET_WORDS فى الـworkflow
MARK_START = "# النص الكامل"
MARK_END = "# ملاحظات المونتاج"

def check_episode(ep, manifest):
    reasons = []
    if ep.get("content_type", manifest.get("content_type")) != "verified_real_story":
        reasons.append("not_verified_real_story")
    facts = ep.get("verified_facts") or []
    if not facts:
        reasons.append("missing_verified_facts")
    elif not all(isinstance(f, str) and len(f.strip()) > 15 for f in facts):
        reasons.append("weak_verified_facts")
    sources = ep.get("sources") or []
    if not sources:
        reasons.append("missing_sources")
    else:
        bad = [s for s in sources if not (s.get("title") and s.get("publisher") and str(s.get("url", "")).startswith("http"))]
        if bad:
            reasons.append("incomplete_source_entry")
        publishers = {str(s.get("publisher", "")).strip() for s in sources if s.get("publisher")}
        if len(publishers) < 2:
            reasons.append("single_publisher_source")
    if not ep.get("writer"):
        reasons.append("missing_writer")
    if not ep.get("last_updated"):
        reasons.append("missing_last_updated")
    if ep.get("published"):
        reasons.append("already_published")
    if ep.get("disabled"):
        reasons.append("disabled:" + str(ep.get("disabled_reason") or "no_reason"))
    for field in ("episode_number", "episode_id", "title", "short_title", "thumbnail_text"):
        if not ep.get(field):
            reasons.append("missing_field:" + field)
    words = 0
    script = ep.get("script_path") or ""
    if not script or not Path(script).is_file():
        reasons.append("missing_script_file")
    else:
        raw = Path(script).read_text(encoding="utf-8")
        if MARK_START not in raw or MARK_END not in raw:
            reasons.append("invalid_script_markers")
        else:
            body = raw.split(MARK_START, 1)[1].split(MARK_END, 1)[0]
            words = len(body.split())
            if words < MIN_WORDS:
                reasons.append(f"script_too_short_{words}_words_min_{MIN_WORDS}")
    return reasons, words

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="content/series/real_stories.json")
    ap.add_argument("--episode", type=int, nargs="*", default=None)
    a = ap.parse_args()
    manifest = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    episodes = sorted(manifest["episodes"], key=lambda e: e.get("episode_number", 0))
    if a.episode:
        episodes = [e for e in episodes if e.get("episode_number") in set(a.episode)]
    else:
        episodes = [e for e in episodes if not e.get("published")]

    failed = 0
    print(f"{'#':>4}  {'كلمات':>7}  {'الحالة':<10}  الأسباب")
    for ep in episodes:
        reasons, words = check_episode(ep, manifest)
        status = "مؤهلة" if not reasons else "مرفوضة"
        if reasons:
            failed += 1
        print(f"{ep.get('episode_number'):>4}  {words:>7}  {status:<10}  {', '.join(reasons) if reasons else '-'}")
        if words and words < TARGET_WORDS and not reasons:
            print(f"        ملاحظة: {words} كلمة — فوق الحد ({MIN_WORDS}) بس تحت الهدف ({TARGET_WORDS}).")
    print(f"\nالمعروض: {len(episodes)} · مرفوض: {failed} · مؤهل: {len(episodes) - failed}")
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
