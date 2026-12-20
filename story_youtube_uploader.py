import os
import json
import base64
import math
import time
import re
import shutil
import subprocess
import asyncio
import requests
from datetime import datetime, timedelta, timezone
import edge_tts
from moviepy import VideoFileClip, concatenate_videoclips, AudioFileClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from pathlib import Path

import voice_chatterbox as VC   # صوت أحمد المستنسخ — المسار المنقول من taqni-factory

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
PEXELS_KEY = os.environ["PEXELS_API_KEY"]
FISH_API_KEY = os.environ.get("FISH_API_KEY", "")
FISH_VOICE_ID = os.environ.get("FISH_VOICE_ID", "")
TTS_BACKEND = os.environ.get("TTS_BACKEND", "chatterbox_cloned").lower()   # main ٢٠ ديسمبر ٨:٥٣ ص
VOICE_REFERENCE_PATH = os.environ.get("VOICE_REFERENCE_PATH", "voice_reference.wav")
# مسار ES-042: صوت جاهز (WAV لكل سطر + timeline.json) بدل أى TTS
WAV_DIR = os.environ.get("WAV_DIR", "").strip()
WAV_TIMELINE = os.environ.get("WAV_TIMELINE", "timeline.json").strip()
XTTS_LANGUAGE = os.environ.get("XTTS_LANGUAGE", "ar")
PUBLISH_DELAY_MINUTES = int(os.environ.get("PUBLISH_DELAY_MINUTES", "0"))
DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in {"1", "true", "yes", "on"}
METADATA_PATH = "story_metadata.json"
STATE_PATH = "upload_state.json"
RUN_STARTED_AT = time.time()
# The rendered master the upload step feeds to YouTube. Same name the workflow
# renders; override with VIDEO_PATH when a run names it differently.
VIDEO_PATH = os.environ.get("VIDEO_PATH", "story.mp4").strip() or "story.mp4"
SERIES_MANIFEST_PATH = os.environ.get("SERIES_MANIFEST_PATH", "content/series/real_stories.json")
GROWTH_POLICY_PATH = os.environ.get("GROWTH_POLICY_PATH", "content/strategy/growth_policy.json")
EPISODE_SELECTOR = os.environ.get("EPISODE_NUMBER", "1").strip().lower()


def load_youtube_token_info(raw):
    """Parse authorized-user JSON or OAuth Playground JSON, optionally base64-wrapped."""
    candidate = (raw or "").lstrip("\ufeff").strip()
    if candidate.lower().startswith("base64:"):
        candidate = candidate.split(":", 1)[1].strip()
    if candidate.startswith("HTTP/"):
        match = re.search(r"\r?\n\r?\n", candidate)
        if match:
            candidate = candidate[match.end():].strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", candidate, flags=re.I).strip()
    try:
        info = json.loads(candidate)
        if isinstance(info, str):
            info = json.loads(info)
    except json.JSONDecodeError:
        try:
            decoded = base64.b64decode(candidate + "=" * (-len(candidate) % 4), validate=True).decode("utf-8-sig").strip()
            info = json.loads(decoded)
        except Exception as exc:
            raise RuntimeError("YT_TOKEN_JSON is neither valid OAuth JSON nor base64-encoded OAuth JSON; secret contents were not printed.") from exc
    if not isinstance(info, dict):
        raise RuntimeError("YT_TOKEN_JSON must contain an OAuth JSON object.")
    if not info.get("token") and info.get("access_token"):
        info["token"] = info["access_token"]
    info.setdefault("client_id", os.getenv("YT_CLIENT_ID", "").strip())
    info.setdefault("client_secret", os.getenv("YT_CLIENT_SECRET", "").strip())
    info.setdefault("token_uri", "https://oauth2.googleapis.com/token")
    if not info.get("scopes") and info.get("scope"):
        info["scopes"] = info["scope"].split()
    missing = [k for k in ("client_id", "client_secret", "refresh_token", "token") if not info.get(k)]
    if missing:
        raise RuntimeError("OAuth JSON is missing: " + ", ".join(missing) + ".")
    # OAuth Playground responses omit expiry; force refresh from refresh_token.
    if not info.get("expiry"):
        info["expiry"] = (datetime.now(timezone.utc) - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return info


def save_json(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

def make_episode_thumbnail(video_path, episode, metadata_path):
    """Render this episode's own 1280x720 thumbnail.jpg next to the metadata file.

    Owner order 2026-12-09: every episode ships its own thumbnail, nothing is
    reused between episodes, and the upload is refused if this step did not run.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
    except ImportError:
        raise SystemExit("THUMBNAIL: Pillow is missing - add Pillow to requirements.txt")

    out_dir = os.path.dirname(os.path.abspath(metadata_path))
    out_path = os.path.join(out_dir, "thumbnail.jpg")
    text = (episode.get("thumbnail_text") or episode.get("title") or "").strip()
    if not text:
        raise SystemExit(
            "THUMBNAIL: episode %r has no thumbnail_text to put on the image"
            % (episode.get("episode_id"),)
        )

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", video_path],
        capture_output=True, text=True, check=True,
    )
    duration = float(probe.stdout.strip() or 0)

    best, best_score = None, -1.0
    for frac in (0.05, 0.12, 0.2, 0.3, 0.4, 0.5, 0.65, 0.8):
        frame_path = os.path.join(out_dir, "_thumb_candidate_%02d.png" % int(frac * 100))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.2f" % max(0.5, duration * frac),
             "-i", video_path, "-frames:v", "1", frame_path],
            check=True,
        )
        img = Image.open(frame_path).convert("RGB")
        gray = img.convert("L").resize((64, 36))
        px = list(gray.getdata())
        mean = sum(px) / len(px)
        var = sum((p - mean) ** 2 for p in px) / len(px)
        # the episode burns its captions low-centre; a frame whose caption band is
        # bright would fight the headline, so it scores lower
        band = gray.crop((13, 21, 51, 33))
        bp = list(band.getdata())
        bright = sum(1 for p in bp if p > 200) / max(1, len(bp))
        score = var * (1 - min(1.0, bright * 3.0)) if mean > 18 else -1.0
        if score > best_score:
            best, best_score = img, score
        os.remove(frame_path)
    if best is None:
        raise SystemExit("THUMBNAIL: every candidate frame was near-black")

    W, H = 1280, 720
    scale = max(W / best.width, H / best.height)
    frame = best.resize(
        (max(W, int(best.width * scale + 0.5)), max(H, int(best.height * scale + 0.5))),
        Image.LANCZOS,
    )
    left = (frame.width - W) // 2
    top = (frame.height - H) // 2
    frame = frame.crop((left, top, left + W, top + H)).convert("RGBA")

    band = int(H * 0.55)
    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for i in range(band):
        gd.rectangle([0, H - band + i, W, H - band + i], fill=(0, 0, 0, int(150 * i / band)))
    frame = Image.alpha_composite(frame, grad)

    font_candidates = [
        os.environ.get("THUMBNAIL_FONT", ""),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets/fonts/thumbnail.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoKufiArabic-Black.ttf",
    ]
    font_path = next((p for p in font_candidates if p and os.path.isfile(p)), None)
    if not font_path:
        raise SystemExit("THUMBNAIL: no font found - set THUMBNAIL_FONT to a .ttf path")

    rtl = any("\u0600" <= ch <= "\u06ff" for ch in text)
    direction = "rtl" if rtl else "ltr"
    language = "ar" if rtl else "en"
    probe_img = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    def measure(size, lines):
        font = ImageFont.truetype(font_path, size, layout_engine=ImageFont.Layout.RAQM)
        widths = [
            probe_img.textbbox((0, 0), ln, font=font, direction=direction, language=language)[2]
            for ln in lines
        ]
        return font, widths

    words = text.split()
    lines = [text]
    size = 120
    font, widths = measure(size, lines)
    while size >= 40:
        font, widths = measure(size, lines)
        if max(widths) <= W - 120:
            break
        if len(lines) == 1 and len(words) > 1:
            mid = (len(words) + 1) // 2
            lines = [" ".join(words[:mid]), " ".join(words[mid:])]
            continue
        size -= 4

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    line_h = int(size * 1.35)
    y = int(H * 0.78) - line_h * len(lines)
    for ln in lines:
        box = ld.textbbox((0, 0), ln, font=font, direction=direction, language=language)
        ld.text(
            ((W - (box[2] - box[0])) // 2 - box[0], y - box[1]), ln, font=font,
            fill=(255, 255, 255, 255), direction=direction, language=language,
        )
        y += line_h

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow.putalpha(layer.split()[3].point(lambda a: int(a * 0.75)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10))
    frame = Image.alpha_composite(frame, shadow)
    frame = Image.alpha_composite(frame, layer)

    out = frame.convert("RGB")
    out.save(out_path, quality=90, optimize=True)
    if os.path.getsize(out_path) > 2 * 1024 * 1024:
        out.save(out_path, quality=75, optimize=True)
    print("thumbnail rendered: %s (%d bytes)" % (out_path, os.path.getsize(out_path)))
    return out_path


def _resolve_episode_thumbnail(episode, metadata_path):
    candidates = []
    env_path = os.environ.get("THUMBNAIL_PATH", "").strip()
    if env_path:
        candidates.append(env_path)
    if isinstance(episode, dict):
        ep_path = str(episode.get("thumbnail_path") or "").strip()
        if ep_path:
            candidates.append(ep_path)
    candidates.append(
        os.path.join(os.path.dirname(os.path.abspath(metadata_path)), "thumbnail.jpg")
    )
    for path in candidates:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            if os.path.getmtime(path) < RUN_STARTED_AT - 5:
                raise SystemExit(
                    "REFUSED: %s exists but was written before this run started - that is "
                    "an older episode's thumbnail. Delete it or render this episode's own "
                    "thumbnail.jpg; the uploader never reuses an older episode's thumbnail."
                    % path
                )
            return path
    raise SystemExit(
        "REFUSED: no thumbnail file for episode %s (title: %r). Looked for: %s. "
        "Save this episode's own thumbnail at the last path, or set THUMBNAIL_PATH. "
        "The uploader never reuses an older episode's thumbnail."
        % (
            episode.get("episode_id") if isinstance(episode, dict) else None,
            episode.get("title") if isinstance(episode, dict) else None,
            ", ".join(candidates),
        )
    )

def load_growth_policy():
    return json.loads(Path(GROWTH_POLICY_PATH).read_text(encoding="utf-8"))


def load_episode():
    manifest = json.loads(Path(SERIES_MANIFEST_PATH).read_text(encoding="utf-8"))
    episodes = sorted(manifest["episodes"], key=lambda item: item["episode_number"])
    is_fictional = manifest.get("content_type") == "fictional_drama"
    if is_fictional:
        eligible = [
            item for item in episodes
            if not item.get("published", False)
            and not item.get("disabled", False)
            and item.get("content_type") == "fictional_drama"
            and item.get("upload_status") not in ("uploading", "uploaded")
            and Path(item.get("script_path", "")).is_file()
        ]
    else:
        eligible = []
        for item in episodes:
            if (item.get("published", False) or item.get("disabled", False)
                    or item.get("upload_status") in ("uploading", "uploaded")
                    or item.get("content_type", manifest.get("content_type")) != "verified_real_story"
                    or not item.get("verified_facts")):
                continue
            # Source-count gate intentionally removed per owner request.
            script_path = item.get("script_path", "")
            if not script_path or not Path(script_path).is_file():
                continue
            raw = Path(script_path).read_text(encoding="utf-8")
            if "# النص الكامل" not in raw or "# ملاحظات المونتاج" not in raw:
                continue
            body = raw.split("# النص الكامل", 1)[1].split("# ملاحظات المونتاج", 1)[0]
            if len(body.split()) < 2400:
                continue
            eligible.append(item)
    if EPISODE_SELECTOR == "next":
        episode = next((item for item in eligible), None)
        if episode is None:
            if is_fictional:
                raise ValueError("لا توجد مسودة درامية خيالية مؤهلة: تأكد من وجود ملف السيناريو وأن الحلقة غير منشورة أو معطلة.")
            raise ValueError(
                "لا توجد حلقة مؤهلة للنشر: أضف حلقة verified_real_story بنص مكتمل ووقائع متحققة "
                "واجعلها غير منشورة وغير معطلة. تم إيقاف الحلقات الخيالية عن مسار القصص الواقعية."
            )
    else:
        try:
            requested_number = int(EPISODE_SELECTOR)
        except ValueError as exc:
            raise ValueError("EPISODE_NUMBER يجب أن يكون رقم حلقة أو next") from exc
        episode = next((item for item in episodes if item["episode_number"] == requested_number), None)
        if episode is None:
            available_numbers = ", ".join(str(item["episode_number"]) for item in episodes)
            raise ValueError(f"الحلقة {requested_number} غير موجودة في ملف السلسلة. أرقام الحلقات المسجلة: {available_numbers}. استخدم EPISODE_NUMBER=next لاختيار حلقة مؤهلة تلقائيًا.")
        if episode not in eligible:
            if is_fictional:
                raise ValueError(f"المسودة {requested_number} غير مؤهلة: يجب أن يكون ملف السيناريو موجودًا وأن تكون غير منشورة أو معطلة.")
            raise ValueError(
                f"الحلقة {requested_number} غير مؤهلة: يجب أن تكون قصة حقيقية بنص مكتمل ووقائع متحققة "
                "وغير منشورة أو معطلة."
            )
    return manifest, episode


def call_gemini(prompt, max_retries=4, base_delay=5, max_output_tokens=8192):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY غير مضبوط؛ هذا المسار لا يعمل إلا إذا كان السيناريو غير موجود محليًا.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={GEMINI_KEY}"
    )
    data = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 1.2,
            "topP": 0.95,
            "maxOutputTokens": max_output_tokens,
        },
    }
    for attempt in range(1, max_retries + 1):
        resp = None
        try:
            resp = requests.post(
                url, headers={"Content-Type": "application/json"}, json=data, timeout=180
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except requests.exceptions.HTTPError:
            status = resp.status_code if resp is not None else None
            if status in (503, 500, 429) and attempt < max_retries:
                delay = base_delay * attempt
                print(f"⚠️ Gemini error {status}, إعادة محاولة بعد {delay} ثانية (محاولة {attempt}/{max_retries})...")
                time.sleep(delay)
                continue
            raise
        except requests.exceptions.RequestException as e:
            if attempt < max_retries:
                delay = base_delay * attempt
                print(f"⚠️ خطأ في الشبكة: {e}, إعادة محاولة بعد {delay} ثانية (محاولة {attempt}/{max_retries})...")
                time.sleep(delay)
                continue
            raise

def generate_story(manifest, episode):
    if episode.get("script_path") and episode.get("content_type") == "verified_real_story":
        raw = Path(episode["script_path"]).read_text(encoding="utf-8")
        start_marker = "# النص الكامل"
        end_marker = "# ملاحظات المونتاج"
        if start_marker not in raw or end_marker not in raw:
            raise ValueError("ملف السيناريو الواقعي لا يحتوي على حدود النص الكامل المتوقعة.")
        story = raw.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()
        spoken_lines = []
        for line in story.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or s == "---":
                continue
            # Visual and music directions live in parentheses; they belong to the
            # edit, never to the narration. Reading them aloud ruins the master.
            if s.startswith("(") and s.endswith(")"):
                continue
            # Speaker labels are markup, not spoken words.
            if re.fullmatch(r"\*\*الراوي:?\*\*", s):
                continue
            spoken_lines.append(s)
        spoken = "\n".join(spoken_lines).strip()
        source_words = len(spoken.split())
        if source_words < 2400:
            raise ValueError(f"سيناريو الحلقة الواقعية أقصر من الحد الأدنى: {source_words} كلمة.")
        print(f"تم تحميل السيناريو الواقعي المكتوب من الريبو مباشرة: {source_words} كلمة.")
        return spoken

    if episode.get("content_type") == "fictional_drama":
        raw = Path(episode["script_path"]).read_text(encoding="utf-8")
        start_marker = "# النص الكامل"
        end_marker = "# ملاحظات المونتاج"
        if start_marker not in raw or end_marker not in raw:
            raise ValueError("ملف السيناريو لا يحتوي على حدود النص الكامل المتوقعة.")
        story = raw.split(start_marker, 1)[1].split(end_marker, 1)[0]
        lines = []
        for line in story.splitlines():
            stripped = line.strip()
            if not stripped or stripped == "---":
                continue
            if stripped.startswith("#"):
                continue
            if stripped.startswith("**التوقيت التقريبي:"):
                continue
            if stripped.startswith("(") and stripped.endswith(")"):
                continue
            line = re.sub(r"\*\*(.*?)\*\*", r"\1", line)
            lines.append(line.strip())
        spoken = "\n".join(lines).strip()
        source_words = len(spoken.split())
        if source_words < 3000:
            raise ValueError(f"نص الحلقة الأصلي أقصر من الحد الأدنى المطلوب: {source_words} كلمة.")
        print(f"تم تحميل السيناريو المكتوب من الريبو مباشرة دون استدعاء Gemini: {source_words} كلمة.")
        return spoken

    growth_policy = load_growth_policy()
    sources = "\\n".join(
        f"- {source['title']} — {source['publisher']} — {source['url']}"
        for source in episode["sources"]
    )
    target_words = episode.get("target_words", 1800)
    prompt_parts = [
        f"اكتب نصًا عربيًا أصليًا للحلقة {episode['episode_number']} من سلسلة «{manifest['series_title']}».",
        f"الموضوع: {episode['topic']}",
        f"العنوان التحريري: {episode['title']}",
        f"الافتتاحية: {episode['opening_hook']}",
        "نوع المحتوى: قصة اجتماعية أسرية واقعية موثقة. لا تستخدم إلا الوقائع الواردة في قائمة الوقائع المتحققة والمصادر أدناه.",
        "الوقائع المتحققة التي يجب الالتزام بها:\\n" + "\\n".join("- " + fact for fact in episode.get("verified_facts", [])),
        "ممنوع اختلاق حوار أو مشاهد خاصة أو دوافع أو أسماء أو تواريخ أو أرقام أو نتائج.",
        "إذا تضمنت القضية جريمة أو عنفًا، فهذه حلقة اجتماعية وثائقية: امتنع تمامًا عن أي وصف دموي أو تفصيلي للعنف؛ ركز على السياق الصحفي والقضائي والتاريخي فقط.",
        "لا تنقل صياغة المصادر حرفيًا؛ اكتب شرحًا وسردًا أصليًا مع ذكر المصدر في الوصف.",
        "إذا تعارضت المصادر أو لم تثبت معلومة، وضّح عدم اليقين ولا تعرضها كحقيقة.",
        "احمِ خصوصية الأشخاص غير المعروفين؛ لا تضف بيانات تعريفية أو تفاصيل شخصية غير منشورة وضرورية.",
        f"المصادر المعتمدة:\\n{sources}",
        f"الطول المستهدف نحو {target_words} كلمة، والسرد باللهجة المصرية البيضاء.",
        f"ضع دعوة واحدة طبيعية بعد أول {growth_policy['cta']['never_before_core_hook_seconds']} ثانية، ثم خاتمة موجزة.",
        "أخرج متن السرد فقط دون Markdown أو JSON أو عناوين تقنية."
    ]
    return call_gemini("\\n\\n".join(prompt_parts), max_output_tokens=12288).strip()


def generate_metadata(story_text, max_attempts=3):
    prompt = (
        "اقرأ القصة التالية ثم أعطني معلومات عنها:\n\n"
        f"القصة:\n{story_text[:1500]}...\n\n"
        "أعطني:\n"
        "- عنوان جذاب للفيديو (أقل من 90 حرف)\n"
        "- وصف قصير للفيديو (3-4 جمل)\n"
        "- 8 كلمات مفتاحية بالإنجليزية تصف مشاهد بصرية مناسبة لهذه القصة (مثل: forest, night city, ocean waves)\n\n"
        "أعد الإجابة بصيغة JSON فقط بدون أي نص إضافي أو علامات markdown، بالشكل التالي:\n"
        '{"title": "...", "description": "...", "visual_keywords": ["...", "..."]}'
    )

    last_error = None
    for attempt in range(1, max_attempts + 1):
        # نزود الـ token budget مع كل محاولة فاشلة، لأن القطع بيحصل غالبًا
        # لأن الرد بيتقطع قبل ما يخلص (خصوصًا مع النص العربي اللي بياخد
        # توكنز أكتر من الإنجليزي لنفس عدد الكلمات).
        tokens_budget = 1024 + (attempt - 1) * 1024
        raw = call_gemini(prompt, max_output_tokens=tokens_budget).strip()

        # تنظيف أي markdown fences من البداية والنهاية
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:]
        raw = raw.strip()

        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            last_error = e
            # محاولة إصلاح: ياخد بس من أول { لحد آخر } موجودة في النص
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end != -1 and end > start:
                try:
                    return json.loads(raw[start:end + 1])
                except json.JSONDecodeError as e2:
                    last_error = e2
            print(
                f"⚠️ رد Gemini كان JSON غير مكتمل (محاولة {attempt}/{max_attempts}), "
                f"هنعيد المحاولة بـ token budget أكبر..."
            )

    # لو كل المحاولات فشلت، منوقعش البرنامج كله - نرجع قيم افتراضية
    # عشان الفيديو يكمل ويتنشر بعنوان ووصف عام بدل ما الـ run كله يفشل
    print(f"❌ فشلت كل محاولات توليد الـ metadata ({last_error}), هنستخدم قيم افتراضية")
    return {
        "title": "قصة مثيرة ستأخذك في رحلة لا تُنسى",
        "description": "قصة سردية مشوقة من إعداد الذكاء الاصطناعي، استمتع بالمشاهدة.",
        "visual_keywords": [
            "mystery", "night", "forest", "dramatic lighting",
            "cinematic", "storytelling", "shadows", "suspense",
        ],
    }


def generate_content():
    manifest, episode = load_episode()
    story_text = generate_story(manifest, episode)
    return {
        "manifest": manifest,
        "episode": episode,
        "story": story_text,
        "title": episode["title"],
        "description": episode["description"],
        "visual_keywords": episode["visual_keywords"],
    }


content = generate_content()
growth_policy = load_growth_policy()
manifest = content["manifest"]
episode = content["episode"]
story_text = content["story"]
video_title = content["title"]
description = content["description"]

def generate_teaser_script(manifest, episode, story_text):
    """Build the teaser locally from the supplied screenplay; no Gemini call."""
    hook = re.sub(r"\s+", " ", episode.get("opening_hook", "")).strip()
    clean_story = re.sub(r"[*#_>`]", " ", story_text)
    clean_story = re.sub(r"\s+", " ", clean_story).strip()
    combined = (hook + " " + clean_story).split()
    teaser = " ".join(combined[:78])
    if episode.get("content_type") == "fictional_drama":
        teaser = "هذه حكاية درامية خيالية. " + teaser
    cta = "شاهد القصة كاملة على قناة قصص واقعيه."
    teaser = (teaser + " " + cta).strip()
    if len(teaser.split()) > 105:
        teaser = " ".join(teaser.split()[:96]) + " " + cta
    count = len(teaser.split())
    if count < 35:
        raise ValueError(f"نص الريلز أقصر من الحد المطلوب ({count} كلمة). راجع نص الحلقة.")
    print(f"تم إنشاء نص الريلز محليًا دون Gemini ({count} كلمة).")
    return teaser


keywords = content["visual_keywords"]
teaser_script = generate_teaser_script(manifest, episode, story_text)

print(f"تم اختيار السلسلة: {manifest['series_title']}")
print(f"الحلقة {episode['episode_number']}: {video_title}")
print(f"عدد كلمات القصة: {len(story_text.split())}")
sources_text = "\n".join(f"{source['title']} — {source['publisher']}: {source['url']}" for source in episode['sources'])
save_json(
    METADATA_PATH,
    {
        "series_id": manifest["series_id"],
        "series_title": manifest["series_title"],
        "episode_id": episode["episode_id"],
        "episode_number": episode["episode_number"],
        "title": video_title,
        "short_title": episode.get("short_title", video_title),
        "description": description,
        "tags": keywords,
        "story_word_count": len(story_text.split()),
        "target_duration_minutes": manifest["target_duration_minutes"],
        "playlist_title": manifest["playlist_title"],
        "thumbnail_text": episode["thumbnail_text"],
        "opening_hook": episode["opening_hook"],
        "teaser_script": teaser_script,
        "cta_policy": growth_policy["cta"],
        "tts_backend": TTS_BACKEND,
        "sources": episode["sources"],
    },
)


def _split_text_for_tts(text, max_chars=1500):
    """Splits long text into chunks at sentence boundaries so it stays under
    typical TTS API length limits, without cutting words/sentences mid-way."""
    sentences = re.split(r"(?<=[.!؟?\n])\s+", text)
    chunks, current = [], ""
    for s in sentences:
        if len(current) + len(s) + 1 > max_chars and current:
            chunks.append(current.strip())
            current = s
        else:
            current = f"{current} {s}".strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks


FISH_TTS_URL = "https://api.fish.audio/v1/tts"
FISH_MODEL = "s2.1-pro-free"


# Channel loudness standard: -16 LUFS integrated, true peak at or below -1.5 dBTP.
# Fixed calibration step: measure the narration, apply the gain that lands the
# programme at -16 LUFS, then a true-peak limiter at -2.5 dBFS (0.75 linear) so
# the encoded MP3 and the muxed MP4 stay under -1.5 dBTP. Gain alone is not
# enough: at +4.2 dB this master peaked at +3.1 dBFS before limiting.
TARGET_LUFS = -16.0
LIMITER_CEILING = 0.75  # linear amplitude == -2.5 dBFS
DELIVERY_TRUE_PEAK = -1.5


def normalize_loudness(path="story.mp3"):
    """Calibrate narration loudness to the channel standard (gain + true-peak limiter)."""
    if os.environ.get("SKIP_LOUDNESS_NORMALIZATION", "").strip().lower() in {"1", "true", "yes"}:
        print("::warning::تم تخطي معايرة اللودنس بناءً على SKIP_LOUDNESS_NORMALIZATION.")
        return
    try:
        measured = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", path,
             "-af", f"loudnorm=I={TARGET_LUFS}:TP={DELIVERY_TRUE_PEAK}:LRA=11:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        ).stderr
        payload = json.loads(measured[measured.rindex("{"): measured.rindex("}") + 1])
        input_i = float(payload["input_i"])
        input_tp = float(payload["input_tp"])
    except Exception as exc:
        print(f"::warning::تعذر قياس اللودنس ({exc})؛ سيتم استخدام الصوت كما هو.")
        return
    gain_db = max(0.0, min(12.0, TARGET_LUFS - input_i))
    normalized = path + ".norm.mp3"
    chain = (
        f"volume={gain_db:.2f}dB,"
        f"alimiter=level=disabled:limit={LIMITER_CEILING}:attack=5:release=50"
    )
    done = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-nostats", "-i", path, "-af", chain,
         "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-q:a", "2", normalized],
        capture_output=True, text=True,
    )
    if done.returncode != 0 or not os.path.exists(normalized) or os.path.getsize(normalized) < 1000:
        print("::warning::فشل تطبيق معايرة اللودنس؛ سيتم استخدام الصوت الأصلي.")
        if os.path.exists(normalized):
            os.remove(normalized)
        return
    os.replace(normalized, path)
    print(
        f"✅ معايرة الصوت: كان {input_i} LUFS / ذروة {input_tp} dBTP، "
        f"واتطبق gain {gain_db:.2f} dB مع ليميتر ذروة عند -2.5 dBFS."
    )


def _make_audio_xtts():
    """Generate Arabic speech locally by cloning the user's reference voice."""
    if not Path(VOICE_REFERENCE_PATH).exists():
        raise FileNotFoundError(f"VOICE_REFERENCE_PATH غير موجود: {VOICE_REFERENCE_PATH}")
    try:
        from TTS.api import TTS
    except ImportError as exc:
        raise RuntimeError("ثبّت coqui-tts لاستخدام XTTS") from exc

    print("🎙️ توليد الصوت محليًا عبر Coqui XTTS-v2...")
    tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2", gpu=False)
    # XTTS-v2 has a hard limit of 400 tokens; keep Arabic chunks well below it.
    chunks = _split_text_for_tts(story_text, max_chars=350)
    chunk_files = []
    for i, chunk in enumerate(chunks):
        chunk_path = f"xtts_chunk_{i:03d}.wav"
        tts.tts_to_file(
            text=chunk,
            file_path=chunk_path,
            speaker_wav=VOICE_REFERENCE_PATH,
            language=XTTS_LANGUAGE,
            split_sentences=False,
        )
        chunk_files.append(chunk_path)
        print(f"   ✅ XTTS جزء {i + 1}/{len(chunks)}")

    list_path = "xtts_chunks.txt"
    with open(list_path, "w", encoding="utf-8") as f:
        for cf in chunk_files:
            f.write(f"file '{cf}'\n")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
         "-ar", "24000", "-ac", "1", "story.mp3"],
        check=True, capture_output=True,
    )
    for cf in chunk_files:
        os.remove(cf)
    os.remove(list_path)


def _make_audio_fish():
    """Generate story.mp3 using Fish Audio REST API (voice cloning via
    reference_id = صوتك المستنسخ). Splits long text into chunks (API length
    limits), synthesizes each, then concatenates them with ffmpeg. Any failure
    stops production; a different voice must never be substituted."""
    if not FISH_API_KEY:
        raise RuntimeError("FISH_API_KEY غير موجود")
    if not FISH_VOICE_ID:
        raise RuntimeError("FISH_VOICE_ID غير موجود")

    headers = {
        "Authorization": f"Bearer {FISH_API_KEY}",
        "Content-Type": "application/json",
        "model": FISH_MODEL,
    }

    chunks = _split_text_for_tts(story_text)
    print(f"🐟 توليد الصوت عبر Fish Audio ({len(chunks)} جزء)...")

    chunk_files = []
    for i, chunk in enumerate(chunks):
        payload = {
            "text": chunk,
            "reference_id": FISH_VOICE_ID,
            "format": "mp3",
        }
        resp = requests.post(FISH_TTS_URL, headers=headers, json=payload, timeout=120)
        resp.raise_for_status()

        chunk_path = f"fish_chunk_{i:03d}.mp3"
        with open(chunk_path, "wb") as f:
            f.write(resp.content)
        chunk_files.append(chunk_path)
        print(f"   ✅ جزء {i + 1}/{len(chunks)}")

    if len(chunk_files) == 1:
        os.replace(chunk_files[0], "story.mp3")
        return

    list_path = "fish_chunks.txt"
    with open(list_path, "w", encoding="utf-8") as f:
        for cf in chunk_files:
            f.write(f"file '{cf}'\n")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
         "-c", "copy", "story.mp3"],
        check=True, capture_output=True,
    )
    for cf in chunk_files:
        os.remove(cf)
    os.remove(list_path)


def _split_edge_text(text, max_chars=1800):
    """Split long Arabic narration at sentence/word boundaries for Edge TTS."""
    sentences = re.split(r"(?<=[.!؟?])\s+|\n+", text.strip())
    chunks, current = [], ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            if cut < max_chars // 2:
                cut = max_chars
            piece, sentence = sentence[:cut].strip(), sentence[cut:].strip()
            if piece:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(piece)
        candidate = (current + " " + sentence).strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


async def _make_audio_edge():
    edge_rate = "-18%" if episode.get("content_type") == "fictional_drama" else "+0%"
    chunks = _split_edge_text(story_text)
    if not chunks:
        raise ValueError("نص القصة فارغ؛ لا يمكن إنشاء الصوت.")
    print(f"بدء Edge TTS: تقسيم القصة إلى {len(chunks)} جزءًا.")
    generated = []
    try:
        for index, chunk in enumerate(chunks, start=1):
            part_path = f"edge_part_{index:03d}.mp3"
            last_error = None
            for attempt in range(1, 4):
                try:
                    communicate = edge_tts.Communicate(
                        chunk, "ar-EG-ShakirNeural", rate=edge_rate
                    )
                    await communicate.save(part_path)
                    if not os.path.exists(part_path) or os.path.getsize(part_path) < 1000:
                        raise RuntimeError("Edge TTS returned an empty/too-small audio file.")
                    generated.append(part_path)
                    print(f"✅ Edge TTS جزء {index}/{len(chunks)}")
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    if os.path.exists(part_path):
                        os.remove(part_path)
                    if attempt < 3:
                        delay = 4 * attempt
                        print(f"⚠️ فشل الجزء {index} (محاولة {attempt}/3): {exc}; إعادة المحاولة بعد {delay} ثوانٍ.")
                        await asyncio.sleep(delay)
            if last_error is not None:
                raise RuntimeError(f"فشل Edge TTS في الجزء {index}/{len(chunks)}: {last_error}") from last_error

        concat_list = "edge_audio_parts.txt"
        with open(concat_list, "w", encoding="utf-8") as handle:
            for part in generated:
                handle.write(f"file '{os.path.abspath(part)}'\n")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_list,
                 "-c:a", "libmp3lame", "-q:a", "2", "story.mp3"],
                check=True, capture_output=True, text=True,
            )
        except subprocess.CalledProcessError as exc:
            print("❌ FFmpeg concat stderr:")
            print((exc.stderr or exc.stdout or str(exc)).strip())
            raise
        if not os.path.exists("story.mp3") or os.path.getsize("story.mp3") < 1000:
            raise RuntimeError("لم ينتج FFmpeg ملف story.mp3 صالحًا.")
        print(f"✅ تم دمج {len(generated)} جزءًا صوتيًا في story.mp3")
    finally:
        for part in generated:
            if os.path.exists(part):
                os.remove(part)
        if os.path.exists("edge_audio_parts.txt"):
            os.remove("edge_audio_parts.txt")


CHATTERBOX_CHUNK_CHARS = int(os.environ.get("CHATTERBOX_CHUNK_CHARS", "220"))
CB_CACHE_DIR = os.environ.get("CB_CACHE_DIR", ".tts_cache_cb")


def _cb_cache_key(text):
    """مفتاح المقطع = النص + كل ما يغيّر الصوت. تغيير أى بارامتر ⇒ مقطع جديد."""
    import hashlib
    ref = ""
    try:
        ref = hashlib.sha256(open(VC.CHATTERBOX_REF, "rb").read()).hexdigest()
    except Exception:
        pass
    blob = "|".join([text, VC.CHATTERBOX_MODEL, VC.CHATTERBOX_REVISION, ref,
                     str(VC.CHATTERBOX_EXAGGERATION), str(VC.CHATTERBOX_CFG_WEIGHT)])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def _make_audio_chatterbox():
    """story.mp3 بصوت أحمد المستنسخ عبر Chatterbox (NAMAA Egyptian).

    **مفيش بديل صامت:** المحرك بيتفحص الأول، وأى قيمة غير `chatterbox`/`chatterbox_cloned`
    بترفض قبل ما يتولد ثانية صوت واحدة. و`fish` و`edge` و`xtts` مابقوش مسارات متاحة.
    """
    engine = VC.require_cloned_engine(TTS_BACKEND)
    # **مقاطع قصيرة للـChatterbox** (٢٠ ديسمبر ٩:٢٨ ص): `_split_text_for_tts` بتقسّم على
    # ١٥٠٠ حرف — مناسب لـAPI، ومش مناسب لموديل محلى: أول مقطع طلع **٠٫٢٦ ثانية** والـmodel
    # وقف بـ«repetition of token» وطبع EOS. الـTTS المحلى بيتقسّم جملة‑جملة.
    chunks = _split_text_for_tts(story_text, max_chars=CHATTERBOX_CHUNK_CHARS)
    model = VC.load_model()
    print("🎙️ توليد الصوت عبر Chatterbox (%d جزء · exag=%.1f · ref=%s)"
          % (len(chunks), VC.CHATTERBOX_EXAGGERATION, VC.CHATTERBOX_REF))
    # **كاش لكل مقطع** (main ٢٨ ديسمبر… يعنى النهاردة): الرندر على CPU بياخد ساعات،
    # والـrunner بيسقّط عند ١٨٠ دقيقة. الكاش بيخلى إعادة التشغيل تكمّل من آخر مقطع
    # بدل ما تبدأ من الصفر — ومن غيره أى سقوط = صفر تقدّم.
    os.makedirs(CB_CACHE_DIR, exist_ok=True)
    parts, hits = [], 0
    for i, chunk in enumerate(chunks):
        key = _cb_cache_key(chunk.strip())
        cached = os.path.join(CB_CACHE_DIR, key + ".wav")
        part = "cb_chunk_%03d.wav" % i
        if os.path.exists(cached) and os.path.getsize(cached) > 0:
            shutil.copyfile(cached, part)
            hits += 1
        else:
            VC.synthesize(model, chunk.strip(), part)
            shutil.copyfile(part, cached)
        parts.append(part)
        print("   ✅ جزء %d/%d (%.2fs)%s" % (i + 1, len(chunks), VC._dur(part),
                                             " [cache]" if os.path.exists(cached) and hits else ""))
    print("🎙️ مقاطع من الكاش: %d/%d" % (hits, len(chunks)))
    list_path = "cb_chunks.txt"
    with open(list_path, "w", encoding="utf-8") as f:
        for part in parts:
            f.write("file '%s'\n" % part)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", list_path, "-ar", str(VC.OUT_SR), "-ac", "1",
                    "-c:a", "libmp3lame", "-q:a", "2", "story.mp3"], check=True)
    for part in parts:
        os.remove(part)
    os.remove(list_path)
    # **ملف النص المنطوق** (main ٢٠ ديسمبر ٨:٥٩ ص): بوابة الوصف بتقابل الوصف بالفيديو،
    # ونص الفيديو هو اللى الـTTS قراه بالحرف. بنكتبه من نفس المقاطع اللى اتولدت — مش
    # استخراج ولا تخمين. والمسار `state/captions/<episode>.txt` (البوابة بتقبل .srt و.txt).
    try:
        os.makedirs(os.path.join("state", "captions"), exist_ok=True)
        _spoken = os.path.join("state", "captions", "ep%s.txt" % episode.get("episode_number", "next"))
        with open(_spoken, "w", encoding="utf-8") as f:
            f.write("\n".join(c.strip() for c in chunks if c.strip()))
        print("📝 النص المنطوق: %s (%d مقطع)" % (_spoken, len(chunks)))
    except Exception as _e:
        raise SystemExit("SPOKEN_TEXT_WRITE_FAILED: مش قادر أكتب نص الفيديو (%s) — البوابة هتبقى بلا بيانات" % _e)
    # **الإثبات لكل حلقة، مش فى اللوج بس.**
    prov = VC.provenance()
    prov.update({"lines": len(chunks), "engine_declared": engine})
    save_json("voice_provenance.json", prov)
    print("🔊 صوت Chatterbox جاهز · %d جزء · %s" % (len(chunks), prov["reference_sha256"][:12] if prov.get("reference_sha256") else "بلا بصمة كليب"))


def build_audio_from_wavs(wav_dir, timeline, out_path="story.mp3"):
    """يبنى story.mp3 من ملفات WAV جاهزة (ES-042) — بدون أى TTS.

    timeline.json: {"lines":[{"index":1,"file":"line_001.wav","start":0.0,"duration":3.4}], "total_duration":...}
    الفراغات بين الأسطر بتتملى صمت، فالمدة النهائية = آخر start + مدة آخر سطر.
    """
    d = Path(wav_dir)
    if not d.is_dir():
        raise RuntimeError(f"WAV_DIR مش موجود: {wav_dir}")
    tl = Path(timeline)
    lines = []
    if tl.is_file():
        data = json.loads(tl.read_text(encoding="utf-8"))
        for line in data.get("lines") or []:
            name = line.get("file") or ""
            p = d / name
            if not name or not p.is_file():
                raise RuntimeError(f"timeline.json بيشاور على ملف مش موجود: {name!r}")
            dur = line.get("duration")
            if not dur:
                probe = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                                        "-of","default=nw=1:nk=1",str(p)],capture_output=True,text=True,check=True)
                dur = float(probe.stdout.strip() or 0)
            lines.append({"file": p, "start": float(line.get("start") or 0.0), "duration": float(dur)})
        lines.sort(key=lambda x: x["start"])
    else:
        files = sorted(p for p in d.iterdir() if p.suffix.lower() in (".wav", ".mp3", ".m4a"))
        if not files:
            raise RuntimeError(f"مفيش ملفات صوت فى {wav_dir} ومفيش {timeline}")
        cursor = 0.0
        for p in files:
            probe = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                                    "-of","default=nw=1:nk=1",str(p)],capture_output=True,text=True,check=True)
            dur = float(probe.stdout.strip() or 0)
            lines.append({"file": p, "start": cursor, "duration": dur})
            cursor += dur
    if not lines:
        raise RuntimeError("timeline.json مفيهوش أسطر")

    if len(lines) == 1:
        shutil.copyfile(lines[0]["file"], out_path)
        return {"lines": 1, "duration": lines[0]["duration"], "mode": "single"}

    work = Path("wav_concat")
    work.mkdir(exist_ok=True)
    entries, cursor, silences = [], 0.0, 0
    for line in lines:
        gap = line["start"] - cursor
        if gap > 0.05:
            sp = work / f"sil_{silences:04d}.wav"
            silences += 1
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i",
                            f"anullsrc=r=48000:cl=stereo:d={gap:.3f}","-ar","48000","-ac","2",str(sp)],check=True)
            entries.append(sp)
        entries.append(line["file"])
        cursor = line["start"] + line["duration"]
    listfile = Path("wav_concat.txt")
    listfile.write_text("".join(f"file '{p.resolve()}'\n" for p in entries), encoding="utf-8")
    subprocess.run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",str(listfile),
                    "-ar","48000","-ac","2","-c:a","libmp3lame","-q:a","2",out_path],check=True)
    listfile.unlink(missing_ok=True)
    for p in work.glob("*.wav"):
        p.unlink()
    work.rmdir()
    if not os.path.exists(out_path) or os.path.getsize(out_path) < 1000:
        raise RuntimeError("ملف story.mp3 الناتج مش صالح")
    # المدة من الملف نفسه، مش من الجمع: الجمع كان بيرجّع 2.8 والملف 3.74، والرندر
    # لو خد المدة من الـreturn آخر 0.9 ثانية من الصوت بتتقطع.
    real = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                           "-of", "default=nw=1:nk=1", out_path],
                          capture_output=True, text=True, check=True)
    real_duration = float(real.stdout.strip() or 0) or cursor
    return {"lines": len(lines), "duration": real_duration, "timeline_duration": cursor,
            "mode": "concat+silence", "silences": silences}


if WAV_DIR:
    # صوت ES-042 جاهز: مفيش TTS خالص، ومفيش احتمال نستخدم صوت تانى.
    # لازم يتنفّذ قبل بلوك الـTTS ومش بعده: الأول كان بيشتغل بعد Fish، فالحلقة
    # كانت بتنادى Fish وتدفع تمنه وتاخد خطر الترخيص، وبعدين الـWAV يكتب فوق الملف.
    # والأسوأ: لو Fish وقع، الـraise كان بيقتل الـrun قبل ما الـWAV يشتغل أصلاً.
    _wav_info = build_audio_from_wavs(WAV_DIR, WAV_TIMELINE, "story.mp3")
    print(f"🔊 صوت جاهز (WAV_DIR={WAV_DIR}) — مفيش TTS: {_wav_info}")
else:
    try:
        # **الأبواب المقفولة (main ٢٠ ديسمبر ٨:٥٣ ص):** fish/edge/xtts مابقوش مسارات.
        # `tare-bot` مكان فيه Chatterbox خالص، وكل الـ٥٢ فيديو المنشورين بصوت Fish.
        VC.require_cloned_engine(TTS_BACKEND)
        _make_audio_chatterbox()
    except Exception as e:
        print(f"❌ فشل محرك الصوت المطلوب ({TTS_BACKEND})؛ تم إيقاف الإنتاج لمنع استخدام صوت مختلف: {e}")
        raise
    print(f"🔊 صوت جاهز من ES-042 (WAV_DIR={WAV_DIR}): {_wav_info}")

def _measure_loudness(path):
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", path,
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, check=True).stderr
    return json.loads(out[out.rindex("{"): out.rindex("}") + 1])


def apply_single_gain(path="story.mp3", target_lufs=TARGET_LUFS, peak_ceiling=-1.0):
    """رفع واحد ثابت للماستر المجمّع لحد معيار القناة — من غير أى معالجة ديناميكية.

    حزمة ES-042/ES-049 بتتطبّع سطر سطر، لكن الفراغات بين الأسطر بتنزّل متوسط
    الماستر المجمّع (قِيس: -18.27 LUFS). الفرق بين الأسطر بيفضل زى ما هو — إحنا
    بنرفع الماستر كله، مش بنسوّى الأسطر. لو الذروة عدّت السقف بعد الـgain،
    الـgain بيتقلّل للمقدار اللى يخليها على السقف بالظبط.
    """
    m = _measure_loudness(path)
    measured_i, measured_tp = float(m["input_i"]), float(m["input_tp"])
    gain = max(0.0, target_lufs - measured_i)
    if measured_tp + gain > peak_ceiling:
        gain = max(0.0, peak_ceiling - measured_tp)
        capped = True
    else:
        capped = False
    if gain <= 0.01:
        print(f"🔎 الصوت على المعيار أصلاً ({measured_i} LUFS) — مفيش gain.")
        return {"gain_db": 0.0, "measured_lufs": measured_i, "measured_tp": measured_tp}
    out = path + ".gain.mp3"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostats", "-i", path,
                    "-af", f"volume={gain:.2f}dB", "-c:a", "libmp3lame", "-q:a", "2", out],
                   capture_output=True, text=True, check=True)
    os.replace(out, path)
    after = _measure_loudness(path)
    print(f"🎚️ gain واحد {gain:.2f} dB (من غير limiter)"
          f"{' — مقلّل عشان الذروة' if capped else ''}: "
          f"{measured_i} → {after['input_i']} LUFS · ذروة {after['input_tp']} dBTP")
    return {"gain_db": round(gain, 2), "measured_lufs": measured_i,
            "after_lufs": float(after["input_i"]), "after_tp": float(after["input_tp"]),
            "peak_capped": capped}


if WAV_DIR:
    # وضع الصوت الجاهز (ES-042/ES-049): ممنوع loudnorm تانى — ده تطبيع مزدوج.
    # بس gain واحد للوصول لمعيار القناة، من غير limiter ومن غير أى معالجة ديناميكية.
    try:
        _gain_info = apply_single_gain("story.mp3")
    except Exception as _exc:
        print(f"::warning::تعذر ضبط الـgain فى وضع WAV ({_exc}) — الملف اتساب زى ما هو.")
else:
    normalize_loudness("story.mp3")

audio_clip = AudioFileClip("story.mp3")
target_duration = audio_clip.duration
print(f"مدة الصوت: {target_duration:.1f} ثانية")
# الرقم ده بيحدد أقل عدد مشاهد (المدة ÷ 15)، مش طول المشهد الواحد.
# يعني متوسط المشهد <= 15 ث: 53 مشهد × 8 ث في 7 دقايق مسموح ومقصود.
MIN_SCENE_SECONDS = 15
MAX_EPISODE_SECONDS = 8 * 60    # قرار 8 ديسمبر: الحلقة 6-8 دقايق


def required_scenes(duration, per_scene=MIN_SCENE_SECONDS):
    return max(1, math.ceil(duration / per_scene))


def fetch_pexels_clips(keywords, need_duration):
    """ينزّل مقاطع مختلفة فعلاً: مفيش تكرار لنفس الفيديو، وصفحات متعددة."""
    headers = {"Authorization": PEXELS_KEY}
    clips, seen, total = [], set(), 0.0
    need = required_scenes(need_duration)
    for page in (1, 2, 3, 4, 5):
        for kw in keywords:
            if len(clips) >= need and total >= need_duration:
                return clips
            try:
                resp = requests.get(
                    "https://api.pexels.com/videos/search",
                    headers=headers,
                    params={"query": kw, "orientation": "landscape",
                            "per_page": 80, "page": page, "size": "medium"},
                    timeout=30,
                )
                resp.raise_for_status()
                for video in resp.json().get("videos", []):
                    if video["id"] in seen:
                        continue
                    files = [f for f in video["video_files"] if f.get("width")]
                    if not files:
                        continue
                    files.sort(key=lambda f: f["width"])
                    chosen = next((f for f in files if 480 <= f["width"] <= 1080), files[-1])
                    fname = f"clip_{len(clips):03d}.mp4"
                    with open(fname, "wb") as f:
                        f.write(requests.get(chosen["link"], timeout=60).content)
                    c = VideoFileClip(fname)
                    if c.duration < 2.0:
                        c.close()
                        os.remove(fname)
                        continue
                    total += c.duration
                    c.close()
                    clips.append(fname)
                    seen.add(video["id"])
                    if len(clips) >= need and total >= need_duration:
                        return clips
            except Exception as e:
                print(f"تخطي ({kw}, صفحة {page}) بسبب: {e}")
                continue
    return clips


clip_files = fetch_pexels_clips(keywords, target_duration)
need = required_scenes(target_duration)
print(f"تم تحميل {len(clip_files)} مقطع مختلف (المطلوب {need})")

if target_duration > MAX_EPISODE_SECONDS:
    raise SystemExit(
        f"❌ الحلقة {target_duration / 60:.1f} دقيقة والحد الأقصى "
        f"{MAX_EPISODE_SECONDS / 60:.0f} دقيقة. قصّر النص قبل الرندر."
    )

if len(clip_files) < need:
    raise SystemExit(
        f"❌ مشاهد كافية مش متاحة: {len(clip_files)} من {need}. "
        "مش هنعيد استخدام نفس المقطع."
    )

scene_lengths = None
video_clips_paths = clip_files

try:
    from kaggle_client import render_video_via_kaggle
    kaggle_success = render_video_via_kaggle(
        audio_path="story.mp3",
        clip_files=video_clips_paths,
        target_duration=target_duration,
        output_path="story.mp4",
    )
except Exception as e:
    print(f"⚠️ تخطي Kaggle بسبب خطأ غير متوقع: {e}")
    kaggle_success = False

if not kaggle_success:
    print("↩️ هنكمل الرندر محليًا (Kaggle مش متاح أو فشل)...")
    video_clips = [VideoFileClip(f).resized(width=1280) for f in clip_files]
    scene_lengths = [c.duration for c in video_clips]
    final_video = concatenate_videoclips(video_clips, method="chain")

    if final_video.duration < target_duration * 0.98:
        raise SystemExit(
            f"❌ مجموع المشاهد {final_video.duration:.1f} ث أقل من الصوت "
            f"{target_duration:.1f} ث. اللوب اتشال."
        )

    final_video = final_video.subclipped(0, target_duration)
    final_video = final_video.with_audio(audio_clip)

    print("بعمل الفيديو النهائي...")
    final_video.write_videofile(
        "story.mp4",
        fps=25,
        codec="libx264",
        audio_codec="aac",
        preset="veryfast",
        threads=4,
        ffmpeg_params=["-crf", "23"],
    )

print("الفيديو جاهز")

def assert_scenes_change(video_path, at=(0.02, 0.5, 0.98), tol=6):
    """يرفض الفيديو لو أول فريم ونصه وآخره نفس الصورة.

    المقارنة بصمة إدراكية 16x16 (متوسط السطوع) مش md5: الترميز بيغيّر
    البكسلات شوية حتى لو الصورة واحدة، فالبصمة الإدراكية بتقيس الصورة
    نفسها مش البايتات.
    """
    import io
    import subprocess
    from PIL import Image

    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", video_path],
        capture_output=True, text=True, check=True).stdout)
    dur = float(probe["format"]["duration"])

    def sig(frac):
        t = max(0.0, dur * frac - 0.05)
        png = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video_path,
             "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, check=True).stdout
        im = Image.open(io.BytesIO(png)).convert("L").resize((16, 16))
        px = list(im.getdata())
        avg = sum(px) / len(px)
        return "".join("1" if p > avg else "0" for p in px)

    sigs = [sig(f) for f in at]
    worst = max(sum(1 for a, b in zip(sigs[0], s) if a != b) for s in sigs[1:])
    if worst <= tol:
        raise SystemExit(
            f"❌ الفيديو صورة ساكنة (أقصى فرق {worst}/256). مش هينشر."
        )


# ---------------------------------------------------------------------------
# بوابة ٣: مفيش مشهد بيعيد مشهد قبله في نص الحلقة
# ---------------------------------------------------------------------------
SCENE_FRAMES_PER_SCENE = 4      # ٤ فريمات من كل مشهد، مش كل فريم
SCENE_PIXEL_SIZE = 128          # مقارنة على ١٢٨×١٢٨
SCENE_PIXEL_DELTA = 12          # البكسل "مختلف" لو فرق قناة واحدة أكبر من كده (من ٢٥٥)
SCENE_MAX_DIFF_FRACTION = 0.001  # نسبة البكسلات المختلفة اللي تعتبر الفريمين نفس الحاجة
SCENE_IDENTICAL_FRACTION = 0.0005  # أقل من كده = الفريمين متطابقين فعلًا (كارت)
SCENE_MIN_MATCHING_FRAMES = 3   # مشهد يتحسب مكرر لو ٣ من ٤ فريمات ليهم شبيه
SCENE_STATIC_MIN_FRAMES = 3     # مشهد فيه ٣ فريمات متطابقين = كارت/ساكن، بيتجاهل
# وضع التحذير: بيطبع وبيكمّل. يتحوّل منع لما البوابة تعدّي على حلقة إنتاج حقيقية.
SCENE_GATE_BLOCKING = False


def assert_scenes_distinct(video_path, scene_lengths=None, scene_count=None,
                           frames_per_scene=SCENE_FRAMES_PER_SCENE,
                           pixel_size=SCENE_PIXEL_SIZE,
                           pixel_delta=SCENE_PIXEL_DELTA,
                           max_diff_fraction=SCENE_MAX_DIFF_FRACTION,
                           min_matching_frames=SCENE_MIN_MATCHING_FRAMES,
                           blocking=SCENE_GATE_BLOCKING):
    """يرفض الفيديو لو مشهد جوّاه بيعيد مشهد قبله.

    assert_scenes_change بتاخد ٣ فريمات من طول الفيديو، فبتقفل الصورة
    الساكنة بس؛ مشهد متكرر في النص بيعدي منها (اتقاس فعليًا). دي بتاخد
    كام فريم من كل مشهد وتقارن كل مشهد بالمشاهد اللي قبله بس.

    المقارنة بنسبة البكسلات اللي فرقها قوي على ١٢٨×١٢٨، مش بصمة خشنة:
    محتوى القناة نص على خلفية سودا بنفس القالب، وبصمة ١٦×١٦ و٨×٨ كانت
    بتشوف كارتين عنوان مختلفين متطابقين (فرق ٢.٢ من ٢٥٥) — إنذار كاذب
    على ٣ حلقات حقيقية. النسبة دي بتفرّق: كارت مختلف ٦٪، مكرر ٠٪.

    المشهد اللي ٣ فريمات منه متطابقين (كارت عنوان/لوجو) بيتجاهل: مش
    عيب تكرار، وبوابة الصورة الساكنة هي اللي بتحكم على الفيديو الساكن كله.
    """
    import io
    import subprocess

    import numpy as np
    from PIL import Image

    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", video_path],
        capture_output=True, text=True, check=True).stdout)
    dur = float(probe["format"]["duration"])

    if not scene_lengths:
        n = max(1, int(scene_count or required_scenes(dur)))
        scene_lengths = [dur / n] * n

    def sig(t):
        png = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", video_path,
             "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, check=True).stdout
        im = Image.open(io.BytesIO(png)).convert("RGB").resize((pixel_size, pixel_size))
        return np.asarray(im, dtype=np.int16)

    def diff_fraction(a, b):
        return float((np.abs(a - b).max(axis=2) > pixel_delta).mean())

    def same(a, b):
        return diff_fraction(a, b) <= max_diff_fraction

    def identical(a, b):
        return diff_fraction(a, b) <= SCENE_IDENTICAL_FRACTION

    scenes, cursor = [], 0.0
    for length in scene_lengths:
        if cursor >= dur - 0.05:
            break
        end = min(cursor + length, dur)
        span = max(0.1, end - cursor)
        ts = [cursor + span * (k + 1) / (frames_per_scene + 1) for k in range(frames_per_scene)]
        scenes.append([sig(t) for t in ts])
        cursor = end

    def mostly_static(scene):
        return max(sum(1 for f in scene if identical(f0, f)) for f0 in scene) >= SCENE_STATIC_MIN_FRAMES

    static = [mostly_static(s) for s in scenes]

    repeats = []
    for i in range(1, len(scenes)):
        if static[i]:
            continue
        for j in range(i):
            if static[j]:
                continue
            hits = sum(1 for a in scenes[i] if any(same(a, b) for b in scenes[j]))
            if hits >= min_matching_frames:
                line = (f"المشهد {i + 1} بيعيد المشهد {j + 1} "
                        f"({hits} من {frames_per_scene} فريمات)")
                if blocking:
                    raise SystemExit(f"❌ {line}. مش هينشر.")
                repeats.append(line)

    if repeats:
        for line in repeats[:8]:
            print(f"⚠️ {line}")
        if len(repeats) > 8:
            print(f"⚠️ ... و{len(repeats) - 8} تكرار كمان")
        print(f"⚠️ بوابة المشاهد: {len(repeats)} تكرار — الفيديو كمّل "
              f"(وضع تحذير، مش منع). {sum(static)} مشهد ساكن اتجاهل.")
    else:
        print(f"✅ المشاهد مختلفة: {len(scenes)} مشهد، مفيش تكرار "
              f"({sum(static)} مشهد ساكن اتجاهل).")


assert_scenes_change("story.mp4")
assert_scenes_distinct("story.mp4", scene_lengths=scene_lengths, scene_count=len(clip_files))

THUMBNAIL_FILE = make_episode_thumbnail(VIDEO_PATH, episode, METADATA_PATH)
print(f"thumbnail for this episode: {THUMBNAIL_FILE}")

save_json(
    STATE_PATH,
    {
        "status": "rendered",
        "video": "story.mp4",
        "metadata": METADATA_PATH,
        "thumbnail_file": THUMBNAIL_FILE,
        "series_id": manifest["series_id"],
        "episode_id": episode["episode_id"],
        "episode_number": episode["episode_number"],
    },
)


SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
token_info = load_youtube_token_info(os.environ["YT_TOKEN_JSON"])
creds = Credentials.from_authorized_user_info(token_info, SCOPES)
if creds.expired and creds.refresh_token:
    creds.refresh(Request())
if not creds.valid:
    raise RuntimeError("YouTube OAuth credentials are invalid or expired.")

youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
channel_response = youtube.channels().list(part="id,snippet", mine=True, maxResults=1).execute()
channels = channel_response.get("items", [])
if not channels:
    raise RuntimeError("OAuth token has no accessible YouTube channel.")
channel = channels[0]
channel_handle = channel.get("snippet", {}).get("customUrl", "").lstrip("@")
expected_handle = os.getenv("YOUTUBE_EXPECTED_HANDLE", "RowatAlwaqe").lstrip("@").casefold()
if not channel_handle or channel_handle.casefold() != expected_handle:
    raise RuntimeError("Safety stop: OAuth token does not belong to the expected @RowatAlwaqe channel.")

# Duplicate-title guard: never upload a title that is already on the channel.
def _norm_title(value):
    return " ".join((value or "").split()).casefold()

def _probe_duration(path):
    """مدة الملف المرندر بالثوانى. صفر لو ffprobe فشل."""
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, check=True)
        return float(probe.stdout.strip() or 0)
    except Exception:
        return 0.0


def _parse_iso_duration(value):
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?$", value or "")
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)


def _title_key(value):
    """عنوان بلا إيموجى ولا ترقيم ولا تشكيل — عشان العنوان اللى اتغيّر شكله يبان."""
    text = _norm_title(value)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def existing_channel_videos(yt):
    """{عنوان مطبّع: [مدد الفيديوهات]} لكل فيديو على القناة."""
    details = yt.channels().list(part="contentDetails", mine=True, maxResults=1).execute()
    uploads_id = details["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pairs, page = [], None
    while True:
        resp = yt.playlistItems().list(part="snippet,contentDetails", playlistId=uploads_id, maxResults=50, pageToken=page).execute()
        for it in resp.get("items", []):
            pairs.append((_norm_title(it.get("snippet", {}).get("title", "")), it["contentDetails"]["videoId"]))
        page = resp.get("nextPageToken")
        if not page:
            break
    durations = {}
    ids = [vid for _, vid in pairs]
    for start in range(0, len(ids), 50):
        chunk = yt.videos().list(part="contentDetails", id=",".join(ids[start:start + 50])).execute()
        for item in chunk.get("items", []):
            durations[item["id"]] = _parse_iso_duration(item["contentDetails"].get("duration", ""))
    out = {}
    for title, vid in pairs:
        out.setdefault(title, []).append(durations.get(vid, 0.0))
    return out

# حارس التكرار: العنوان لوحده، أو عنوان قريب جدًا + نفس المدة (±٣ ث).
DUP_DURATION_TOLERANCE = 3.0
DUP_TITLE_SIMILARITY = 0.90
new_duration = _probe_duration(VIDEO_PATH)
existing_videos = existing_channel_videos(youtube)
duplicate_reason = None
if _norm_title(video_title[:100]) in existing_videos:
    duplicate_reason = "duplicate_title_on_channel"
elif new_duration > 0:
    import difflib
    new_key = _title_key(video_title[:100])
    for known_title, known_durations in existing_videos.items():
        if not known_title:
            continue
        close_title = difflib.SequenceMatcher(None, new_key, _title_key(known_title)).ratio() >= DUP_TITLE_SIMILARITY
        if not close_title:
            continue
        if any(abs(d - new_duration) <= DUP_DURATION_TOLERANCE for d in known_durations if d > 0):
            print(f"::warning::Near-duplicate detected: title {video_title[:60]!r} vs {known_title[:60]!r}, "
                  f"duration {new_duration:.1f}s matches within {DUP_DURATION_TOLERANCE:.0f}s")
            duplicate_reason = "duplicate_title_and_duration"
            break

if duplicate_reason:
    print(f"::warning::Title already exists on the channel, skipping upload: {video_title[:100]} ({duplicate_reason})")
    episode["disabled"] = True
    episode["disabled_reason"] = duplicate_reason
    save_json(SERIES_MANIFEST_PATH, manifest)
    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
    subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=True)
    subprocess.run(["git", "add", SERIES_MANIFEST_PATH], check=True)
    subprocess.run(["git", "commit", "-m", f"chore: skip episode {episode['episode_number']} (title already on channel)"], check=True)
    subprocess.run(["git", "push"], check=True)
    raise SystemExit(0)

hashtags = "#" + " #".join(["قصص", "قصة", "قصص_عربية", "story"])
# 2026-12-15 — أمر أحمد الحرفي: «امسح الشرط من كل القنوات وكل الفيديوهات واياك».
# الإفصاح مكانه الوصف مش الفريم: الشريط المحروق بيتشال، وسطر الإفصاح بيفضل في الوصف.
AI_DISCLOSURE = "التعليق الصوتي في هذه الحلقة مولّد بالذكاء الاصطناعي، والمشاهد المرئية مواد أرشيفية أو مرخصة."
full_description = f"{description}\n\n{AI_DISCLOSURE}\n\nالمصادر:\n{sources_text}\n\nالحلقة {episode['episode_number']} من سلسلة: {manifest['series_title']}\n\nشاهد الحلقة التالية من قائمة التشغيل: {manifest['playlist_title']}\n\n{hashtags}"

scheduled_publish_at = None
privacy_status = "public"
if PUBLISH_DELAY_MINUTES > 0:
    scheduled_publish_at = (
        datetime.now(timezone.utc) + timedelta(minutes=PUBLISH_DELAY_MINUTES)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    privacy_status = "private"

if DRY_RUN:
    # Master-only run: render everything, write the state file, and stop before
    # any YouTube call. The manifest is left untouched so the episode stays
    # eligible and a later real run can publish it.
    save_json(STATE_PATH, {
        "status": "dry_run",
        "dry_run": True,
        "youtube_video_id": None,
        "youtube_url": None,
        "privacy_status": "not_uploaded",
        "video_title": video_title[:100],
        "episode_number": episode.get("episode_number"),
        "verified_handle": channel_handle,
    })
    print("::notice::DRY_RUN=1: master built, YouTube upload skipped (no video was sent to YouTube).")
    raise SystemExit(0)

# First-second hook gate: a FAIL stops the upload before anything reaches YouTube.
HOOK_GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "hook_gate.py")
HOOK_GATE_LOG = os.environ.get("HOOK_GATE_LOG", "hook_gate_log.jsonl")
_hook = subprocess.run(
    ["python3", HOOK_GATE, "story.mp4", "--log", HOOK_GATE_LOG],
    capture_output=True, text=True,
)
if _hook.stdout.strip():
    print(_hook.stdout.strip())
if _hook.returncode != 0:
    if _hook.stderr.strip():
        print(_hook.stderr.strip())
    raise SystemExit(
        "HOOK GATE FAILED: the first second of story.mp4 did not pass the gate "
        "(numbers are in %s). Nothing was uploaded to YouTube." % HOOK_GATE_LOG
    )
print("HOOK GATE: PASS")

# **الصوت مولّد؟** (main ٢٠ ديسمبر ٩:٠٩ ص): أى محرك TTS أو باكدج صوت ES-042 = مولّد.
# صوت بشرى مسجّل بلا TTS = مش مولّد، والمفتاح مايتكتبش.
# ============================================================================
# **البوابة تقرا مصدر الصوت، مش الـbackend** (main، ٢٠ ديسمبر ٩:١٣ ص).
# العيب اللى اتكشف: لو باكدج صوت ES-042 موجود، الپايبلاين **بياخده ومابيشغّلش TTS** —
# فالبوابة كانت بتقرا `TTS_BACKEND=chatterbox_cloned` وتعدّى، والصوت فى الفيديو حاجة تانية.
# **بوابة بتعدّى وهى بتقيس حاجة غير اللى بتقولها.** فالمصدر الوحيد للحقيقة بقى
# `voice_provenance.json`: المحرك + بصمة الكليب. من غيره ⇒ **مفيش نشر**.
# ============================================================================
_VOICE_ENGINES_OK = ("chatterbox", "chatterbox_cloned")
_EXPECTED_REF_SHA256 = "0c1e779fa64d7a712ef7d55dd5ff2abadfd8bae247dc23dad1458f789c697afe"
_PROV_PATH = "voice_provenance.json"
if WAV_DIR:
    _pkg_prov = os.path.join(WAV_DIR, _PROV_PATH)
    if not os.path.exists(_pkg_prov):
        raise SystemExit("VOICE_PROVENANCE_MISSING: الباكدج %s مالوش voice_provenance.json — "
                         "«مش متاح» != «chatterbox» => مفيش نشر." % WAV_DIR)
    shutil.copyfile(_pkg_prov, _PROV_PATH)
try:
    _prov_doc = json.load(open(_PROV_PATH, encoding="utf-8"))
except Exception as _e:
    raise SystemExit("VOICE_PROVENANCE_UNREADABLE: %s (%s) => مفيش نشر." % (_PROV_PATH, _e))
_engine = str(_prov_doc.get("voice_engine") or "").strip().lower()
if _engine not in _VOICE_ENGINES_OK:
    raise SystemExit("VOICE_ENGINE_GATE: المصدر بيقول voice_engine=%r — المسموح %s => مفيش نشر."
                     % (_engine or "unset", list(_VOICE_ENGINES_OK)))
if _prov_doc.get("reference_sha256") != _EXPECTED_REF_SHA256:
    raise SystemExit("VOICE_REF_MISMATCH: بصمة الكليب %r مش %s => مفيش نشر."
                     % (_prov_doc.get("reference_sha256"), _EXPECTED_REF_SHA256))
print("مصدر الصوت متحقق: %s · %s · ref=%s" % (_engine, _prov_doc.get("model"), _EXPECTED_REF_SHA256[:12]))

_VOICE_IS_GENERATED = bool(WAV_DIR) or str(TTS_BACKEND).lower() in (
    "chatterbox_cloned", "chatterbox", "fish", "xtts", "edge")

upload_body = {
    "snippet": {
        "title": video_title[:100],
        "description": full_description,
        "tags": keywords,
        "categoryId": "24",
    },
    "status": {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": False,
        # **أمر ١٥ ديسمبر: مفيش `true` ثابت لكل رفع — المفتاح بيتكتب لما الصوت مولّد بس**
        # (main، ٢٠ ديسمبر ٩:٠٩ ص). العيب الأصلى كان إنه `True` على **كل** فيديو، حتى اللى
        # مش صوت مولّد — مش إنه بيتحط أصلًا.
        **({"containsSyntheticMedia": True} if _VOICE_IS_GENERATED else {}),
        **({"publishAt": scheduled_publish_at} if scheduled_publish_at else {}),
    },
}
# **الإفصاح لازم يكون فى الوصف** (main ٢٠ ديسمبر ٩:٠٨ ص: الإفصاح مكانه الوصف مش الشريط).
if AI_DISCLOSURE not in full_description:
    raise SystemExit("AI_DISCLOSURE_MISSING: سطر الإفصاح مش فى الوصف — مفيش رفع.")

# ============================================================================
# **بوابة الوصف قبل الرفع** (main، ٢٠ ديسمبر ٢٠٢٦ ٨:٥٨ ص): «قابل كل جملة فى الوصف بالفيديو.
# الجملة اللى مش ليها أصل فى الفيديو تتشال.» الوصف بيتقابل بنص الفيديو المنطوق.
# **الترتيب: نص ⇒ صوت ⇒ ملف النص ⇒ وصف ⇒ البوابة ⇒ رفع.**
# خروج ١ = ادعاء مش فى الفيديو ⇒ مفيش رفع. خروج ٣ = مفيش بيانات ⇒ مفيش رفع كمان
# (لأن الملف بنكتبه إحنا فى نفس الـrun؛ غيابه عيب مسار مش «مفيش مخالفة»).
# ============================================================================
_DESC_GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "ops", "checks", "description_claims_gate.py")
_SPOKEN_PATH = os.path.join("state", "captions", "ep%s.txt" % episode.get("episode_number", "next"))
_desc_gate = subprocess.run([sys.executable, _DESC_GATE, "--text", full_description,
                             "--srt", _SPOKEN_PATH, "--json"],
                            capture_output=True, text=True)
print("🧾 description_claims_gate rc=%d" % _desc_gate.returncode)
print(_desc_gate.stdout.strip()[:2000])
if _desc_gate.returncode != 0:
    print("::error::DESCRIPTION_CLAIMS_GATE: الوصف فيه حاجة مش فى الفيديو — مفيش رفع. (%s)"
          % _desc_gate.stdout.strip()[:300])
    raise SystemExit("DESCRIPTION_CLAIMS_GATE_FAIL rc=%d" % _desc_gate.returncode)

THUMBNAIL_FILE = _resolve_episode_thumbnail(episode, METADATA_PATH)

request = youtube.videos().insert(
    part="snippet,status",
    body=upload_body,
    media_body=MediaFileUpload("story.mp4"),
)
# Persist a remote upload lock BEFORE calling YouTube. If upload succeeds but
# a later GitHub step fails, the next scheduled run must not upload this episode again.
episode["upload_status"] = "uploading"
episode["upload_started_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
save_json(SERIES_MANIFEST_PATH, manifest)
subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=True)
subprocess.run(["git", "add", SERIES_MANIFEST_PATH], check=True)
subprocess.run(["git", "commit", "-m", f"chore: reserve episode {episode['episode_number']} before YouTube upload"], check=True)
subprocess.run(["git", "push"], check=True)

# 2026-12-15 — أمر أحمد: الحقل مش بيتكتب، فمسار التراجع بتاعه اتشال معاه.
response = request.execute()
video_id = response.get("id")
if not video_id:
    raise RuntimeError("YouTube upload returned no video ID; episode remains locked to prevent duplicate uploads.")
try:
    youtube.thumbnails().set(
        videoId=video_id, media_body=MediaFileUpload(THUMBNAIL_FILE)
    ).execute()
except Exception as exc:  # the video is already up; make the failure loud, never silent
    raise SystemExit(
        "THUMBNAIL FAILED for %s (file: %s): %s - the video is uploaded but carries "
        "no custom thumbnail. Set it by hand before publishing."
        % (video_id, THUMBNAIL_FILE, exc)
    )
print(f"thumbnail set on {video_id} from {THUMBNAIL_FILE}")
confirmed_privacy = response.get("status", {}).get("privacyStatus")
if confirmed_privacy != privacy_status:
    raise RuntimeError(
        f"YouTube upload status mismatch: requested={privacy_status}, returned={confirmed_privacy}. "
        "The upload may exist; episode remains locked to prevent a duplicate."
    )
episode["youtube_video_id"] = video_id
episode["upload_status"] = "uploaded"
episode["upload_response_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
save_json(SERIES_MANIFEST_PATH, manifest)
verification = youtube.videos().list(part="snippet,status", id=video_id).execute()
verified_items = verification.get("items", [])
if not verified_items:
    save_json(STATE_PATH, {
        "status": "uploaded_unverified", "youtube_video_id": video_id,
        "video": "story.mp4", "metadata": METADATA_PATH,
        "series_id": manifest["series_id"], "episode_id": episode["episode_id"],
        "episode_number": episode["episode_number"], "privacy_status": privacy_status,
    })
    raise RuntimeError(f"YouTube returned video ID {video_id}, but it was not visible in the verification lookup. Duplicate upload is blocked.")
verified_video = verified_items[0]
verified_channel_id = verified_video.get("snippet", {}).get("channelId")
verified_privacy = verified_video.get("status", {}).get("privacyStatus")
if verified_channel_id != channel.get("id") or verified_privacy != privacy_status:
    save_json(STATE_PATH, {
        "status": "uploaded_unverified", "youtube_video_id": video_id,
        "video": "story.mp4", "metadata": METADATA_PATH,
        "series_id": manifest["series_id"], "episode_id": episode["episode_id"],
        "episode_number": episode["episode_number"], "privacy_status": verified_privacy,
    })
    raise RuntimeError(f"YouTube upload verification mismatch (channel_matches={verified_channel_id == channel.get('id')}, privacy={verified_privacy}). Duplicate upload is blocked.")
episode["published"] = True
episode["upload_status"] = "published"
episode["published_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
save_json(SERIES_MANIFEST_PATH, manifest)
save_json(
    STATE_PATH,
    {
        "status": "uploaded",
        "verification": "confirmed_public_on_expected_channel" if privacy_status == "public" else "confirmed_on_expected_channel",
        "youtube_video_id": video_id,
        "youtube_url": f"https://youtube.com/watch?v={video_id}",
        "channel_id": channel.get("id"),
        "channel_title": channel.get("snippet", {}).get("title", ""),
        "video": "story.mp4",
        "metadata": METADATA_PATH,
        "thumbnail_file": THUMBNAIL_FILE,
        "series_id": manifest["series_id"],
        "episode_id": episode["episode_id"],
        "episode_number": episode["episode_number"],
        "privacy_status": privacy_status,
        "scheduled_publish_at": scheduled_publish_at,
    },
)
if scheduled_publish_at:
    print(f"تم التحقق من رفع الفيديو وجدولته للنشر العام: {scheduled_publish_at}")
else:
    print(f"تم التحقق من نشر الفيديو على القناة: https://youtube.com/watch?v={video_id}")


