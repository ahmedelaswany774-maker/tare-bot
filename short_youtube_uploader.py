import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import edge_tts
from moviepy import AudioFileClip, CompositeVideoClip, ImageClip, VideoFileClip, concatenate_videoclips
from PIL import Image, ImageDraw, ImageFont
import arabic_reshaper
from bidi.algorithm import get_display
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

METADATA_PATH = Path(os.environ.get("METADATA_PATH", "story_metadata.json"))
STATE_PATH = Path(os.environ.get("STATE_PATH", "upload_state.json"))
SHORT_STATE_PATH = Path("short_state.json")
SOURCE_VIDEO = Path(os.environ.get("SOURCE_VIDEO", "story.mp4"))
SHORT_VIDEO = Path("story_short.mp4")
VOICE_FILE = Path("teaser_voice.mp3")
CAPTION_DIR = Path("teaser_captions")
MAX_SECONDS = int(os.environ.get("SHORT_MAX_SECONDS", "50"))
DEFER_HOURS = int(os.environ.get("SHORT_DEFER_HOURS", "24"))
SHORT_QUEUE_PATH = Path(os.environ.get("SHORT_QUEUE_PATH", "short_queue.json"))
WIDTH, HEIGHT = 1080, 1920


def save_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse_due(value, default):
    try:
        due_at = datetime.fromisoformat(value) if value else default
    except ValueError:
        due_at = default
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    return due_at


def load_queue():
    if not SHORT_QUEUE_PATH.exists():
        return []
    try:
        items = json.loads(SHORT_QUEUE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    return items if isinstance(items, list) else []


def save_queue(items) -> None:
    SHORT_QUEUE_PATH.write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def enqueue_short(short_path, long_video_id, extra=None):
    """Queue this short once. Identity is (long video, file), so a re-run of the
    same episode never re-queues a short that is waiting or already uploaded."""
    items = load_queue()
    key = "%s:%s" % (long_video_id, short_path)
    for item in items:
        if item.get("key") == key and item.get("status") in (
            "pending",
            "deferred_daily_limit",
            "done",
        ):
            return item
    # One short per DEFER_HOURS: a new item waits until the last upload is that old.
    first_due = _now()
    for done in items:
        if done.get("status") == "done" and done.get("uploaded_at"):
            first_due = max(first_due, _parse_due(done["uploaded_at"], first_due) + timedelta(hours=DEFER_HOURS))
    item = {
        "key": key,
        "short_video": str(short_path),
        "related_long_video_id": long_video_id,
        "status": "pending",
        "attempts": 0,
        "added_at": _now().isoformat(),
        "next_attempt_at": first_due.isoformat(),
    }
    if extra:
        item.update(extra)
    items.append(item)
    save_queue(items)
    return item


def next_due_short():
    """FIFO: the head of the queue decides. Nothing goes up behind a waiting short."""
    now = _now()
    for item in load_queue():
        if item.get("status") not in ("pending", "deferred_daily_limit"):
            continue
        if _parse_due(item.get("next_attempt_at"), now) <= now:
            return item
        print(
            "أول شورت في الطابور مستني لحد %s - مفيش رفع في التشغيل ده."
            % item.get("next_attempt_at")
        )
        return None
    return None


def hold_rest_until_next_day():
    """One short per run: everything still waiting moves to at least DEFER_HOURS ahead."""
    now = _now()
    floor = now + timedelta(hours=DEFER_HOURS)
    items = load_queue()
    changed = False
    for item in items:
        if item.get("status") not in ("pending", "deferred_daily_limit"):
            continue
        if _parse_due(item.get("next_attempt_at"), now) < floor:
            item["next_attempt_at"] = floor.isoformat()
            changed = True
    if changed:
        save_queue(items)
    return items


def mark_done(item, short_video_id) -> None:
    items = load_queue()
    for entry in items:
        if entry.get("key") == item.get("key"):
            entry["status"] = "done"
            entry["short_video_id"] = short_video_id
            entry["uploaded_at"] = _now().isoformat()
    save_queue(items)


def defer_item(item, exc) -> None:
    """Park this short until tomorrow; the file stays queued, nothing is lost."""
    items = load_queue()
    for entry in items:
        if entry.get("key") == item.get("key"):
            entry["status"] = "deferred_daily_limit"
            entry["attempts"] = int(entry.get("attempts") or 0) + 1
            entry["error_reason"] = "uploadLimitExceeded"
            entry["error_text"] = str(exc)[:500]
            entry["deferred_at"] = _now().isoformat()
            entry["next_attempt_at"] = (
                _now() + timedelta(hours=DEFER_HOURS)
            ).isoformat()
    save_queue(items)
    print(
        "حد الرفع اليومي على الحساب (uploadLimitExceeded) - الشورت رجع للطابور، "
        "والمرة الجاية بعد %d ساعة." % DEFER_HOURS
    )


def is_upload_limit_error(exc) -> bool:
    """True only for the account-level daily upload limit (uploadLimitExceeded).

    Anything else (quota, permissions, bad request) must keep failing loudly.
    """
    if not isinstance(exc, HttpError):
        return False
    try:
        content = json.loads(exc.content.decode("utf-8", "replace"))
    except Exception:
        return False
    error = content.get("error") or {}
    for item in error.get("errors") or []:
        if item.get("reason") == "uploadLimitExceeded":
            return True
    return "exceeded the number of videos" in (error.get("message") or "").lower()


def make_caption_image(text, path):
    image = Image.new("RGBA", (WIDTH, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((30, 20, WIDTH - 30, 280), radius=24, fill=(0, 0, 0, 190))
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 50)
    words, lines, current = text.split(), [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) > 27 and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    lines = [get_display(arabic_reshaper.reshape(line)) for line in lines[:3]]
    boxes = [draw.textbbox((0, 0), line, font=font, stroke_width=2) for line in lines]
    total_height = sum(b[3] - b[1] for b in boxes) + 12 * max(0, len(lines) - 1)
    y = (300 - total_height) // 2
    for line, box in zip(lines, boxes):
        tw, th = box[2] - box[0], box[3] - box[1]
        draw.text(((WIDTH - tw) // 2, y), line, font=font, fill="white",
                  stroke_width=2, stroke_fill="black")
        y += th + 12
    image.save(path)


def render_teaser(teaser):
    if not SOURCE_VIDEO.exists():
        raise FileNotFoundError("story.mp4 is missing")
    async def make_voice():
        await edge_tts.Communicate(teaser, "ar-EG-ShakirNeural").save(str(VOICE_FILE))
    asyncio.run(make_voice())
    voice = AudioFileClip(str(VOICE_FILE))
    duration = float(voice.duration)
    if duration > MAX_SECONDS:
        voice.close()
        raise ValueError(f"Teaser narration is {duration:.1f}s; teaser must be regenerated within {MAX_SECONDS}s")
    source = VideoFileClip(str(SOURCE_VIDEO))
    if source.duration < duration:
        raise ValueError("Source story video is shorter than the teaser narration")

    # Select shots from across the full story, rather than reusing only its opening.
    count = max(5, min(9, int(duration // 5)))
    part = duration / count
    clips = []
    max_start = max(0.0, source.duration - part)
    for i in range(count):
        start = max_start * i / max(1, count - 1)
        clip = source.subclipped(start, start + part).resized(height=HEIGHT)
        if clip.w < WIDTH:
            clip = clip.resized(width=WIDTH)
        clip = clip.cropped(x_center=clip.w / 2, y_center=clip.h / 2, width=WIDTH, height=HEIGHT)
        clips.append(clip)
    montage = concatenate_videoclips(clips, method="compose").with_duration(duration).with_audio(voice.subclipped(0, duration))

    CAPTION_DIR.mkdir(exist_ok=True)
    sentences = [s.strip() for s in re.split(r"(?<=[.!؟?])\s+", teaser) if s.strip()]
    if not sentences:
        sentences = [teaser]
    weights = [max(1, len(s.split())) for s in sentences]
    total_weight = sum(weights)
    overlays, cursor = [], 0.0
    for i, (sentence, weight) in enumerate(zip(sentences, weights)):
        seg_duration = duration * weight / total_weight
        image_path = CAPTION_DIR / f"caption_{i:02d}.png"
        make_caption_image(sentence, image_path)
        overlays.append(ImageClip(str(image_path)).with_start(cursor).with_duration(seg_duration).with_position(("center", "bottom")))
        cursor += seg_duration
    final = CompositeVideoClip([montage, *overlays], size=(WIDTH, HEIGHT)).with_duration(duration).with_audio(voice.subclipped(0, duration))
    final.write_videofile(str(SHORT_VIDEO), fps=30, codec="libx264", audio_codec="aac",
                          preset="veryfast", threads=4, ffmpeg_params=["-crf", "22", "-movflags", "+faststart"])
    final.close()
    montage.close()
    source.close()
    voice.close()
    for clip in clips:
        clip.close()


def main():
    metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    long_state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    long_video_id = long_state.get("youtube_video_id")
    if not long_video_id:
        raise ValueError("Long video upload is missing; refusing to publish a teaser")
    teaser = metadata.get("teaser_script", "").strip()
    if not teaser:
        raise ValueError("Missing teaser_script; refusing to upload a raw crop")
    render_teaser(teaser)
    enqueue_short(SHORT_VIDEO, long_video_id)
    item = next_due_short()
    if item is None:
        hold_rest_until_next_day()
        return
    short_to_upload = Path(item["short_video"])

    creds = Credentials.from_authorized_user_info(
        json.loads(os.environ["YT_TOKEN_JSON"]),
        ["https://www.googleapis.com/auth/youtube.upload"],
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)
    long_url = f"https://www.youtube.com/watch?v={long_video_id}"
    title = f"{metadata.get('short_title') or metadata['title']} | #Shorts"
    source_lines = "\n".join(
        f"- {s.get('title', 'مصدر')} — {s.get('publisher', '')}: {s.get('url', '')}"
        for s in metadata.get("sources", [])
    )
    description = (
        f"🎬 شاهد القصة الكاملة: {long_url}\n\n"
        f"الحلقة {metadata.get('episode_number', '')} من سلسلة {metadata.get('series_title', 'قصص واقعيه')}.\n"
        "هذا مقطع تشويقي ولا يكشف نهاية القصة.\n\n"
        f"المصادر:\n{source_lines}\n\n#قصص_واقعية #قصص_حقيقية #Shorts"
    )
    scheduled = long_state.get("scheduled_publish_at")
    short_scheduled = None
    status = {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    if scheduled:
        dt = datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
        # Let the full episode become public first, then release its teaser 15 minutes later.
        teaser_dt = dt + __import__("datetime").timedelta(minutes=15)
        if teaser_dt > datetime.now(timezone.utc):
            short_scheduled = teaser_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "publishAt": short_scheduled}

    try:
        response = youtube.videos().insert(
            part="snippet,status",
            body={"snippet": {
                "title": title[:100], "description": description[:5000],
                "tags": metadata.get("tags", []) + ["Shorts", "قصص واقعية", "القصة الكاملة"],
                "categoryId": "24",
            }, "status": status},
            media_body=MediaFileUpload(str(short_to_upload), mimetype="video/mp4", resumable=True),
        ).execute()
    except HttpError as exc:
        if is_upload_limit_error(exc):
            defer_item(item, exc)
            return
        raise
    short_id = response["id"]
    mark_done(item, short_id)
    hold_rest_until_next_day()
    save_json(SHORT_STATE_PATH, {
        "status": "uploaded", "short_video_id": short_id,
        "related_long_video_id": long_video_id, "episode_id": metadata.get("episode_id"),
        "episode_number": metadata.get("episode_number"), "video": str(short_to_upload),
        "scheduled_publish_at": short_scheduled if status["privacyStatus"] == "private" else None,
        "teaser_script": teaser,
    })
    print(f"تم رفع الريلز التشويقي: https://youtube.com/shorts/{short_id}")
    print(f"رابط الفيديو الكامل في الوصف: {long_url}")


if __name__ == "__main__":
    main()
