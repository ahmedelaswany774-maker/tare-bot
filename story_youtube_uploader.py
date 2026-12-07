import os
import json
import base64
import math
import time
import re
import subprocess
import asyncio
import requests
import traceback
from datetime import datetime, timedelta, timezone
import edge_tts
from story_pacing import plan_chunks, episode_wpm, WPM_MIN, WPM_MAX
from moviepy import (VideoFileClip, ImageClip, ColorClip, concatenate_videoclips,
                     AudioFileClip)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from pathlib import Path

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
PEXELS_KEY = os.environ["PEXELS_API_KEY"]
# Narration audio is produced OUTSIDE this workflow (Kaggle voice kernel: VoxCPM2 for
# Iraqi, Chatterbox for Egyptian) and must be supplied as a file. There is no
# in-workflow TTS: no Fish Audio, no stock-voice fallback.
AUDIO_INPUT_PATH = os.environ.get("NARRATION_AUDIO", "").strip()
VOICE_REFERENCE_PATH = os.environ.get("VOICE_REFERENCE_PATH", "voice_reference.wav")
XTTS_LANGUAGE = os.environ.get("XTTS_LANGUAGE", "ar")
PUBLISH_DELAY_MINUTES = int(os.environ.get("PUBLISH_DELAY_MINUTES", "0"))
# Publishing slot: two uploads a day at most (14:00 and 20:00 Cairo). A slot
# makes the upload private with a scheduled publishAt instead of going live now.
PUBLISH_SLOT = os.environ.get("PUBLISH_SLOT", "").strip()
DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in {"1", "true", "yes", "on"}
METADATA_PATH = "story_metadata.json"
STATE_PATH = "upload_state.json"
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
            # Per-episode floor: an episode may set "min_words"; default stays 2400.
            if len(body.split()) < int(item.get("min_words", 2400)):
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
        # Per-episode floor: an episode may set "min_words"; default stays 2400.
        _min_words = int(episode.get("min_words", 2400))
        if source_words < _min_words:
            raise ValueError(f"سيناريو الحلقة الواقعية أقصر من الحد الأدنى ({_min_words}): {source_words} كلمة.")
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


def _use_supplied_audio():
    """Copy the pre-rendered narration file into story.mp3. No TTS runs here:
    the voice is made in the voice kernel and handed over as a file."""
    if not AUDIO_INPUT_PATH:
        raise SystemExit(
            "❌ مفيش ملف صوت: لازم NARRATION_AUDIO يشاور على ملف السرد الجاهز. "
            "الإنتاج اتوقف — مفيش توليد صوت جوه الـworkflow."
        )
    src = Path(AUDIO_INPUT_PATH)
    if not src.is_file():
        raise SystemExit(f"❌ ملف الصوت مش موجود: {src}")
    print(f"🎙️ صوت جاهز من {src.name} ({src.stat().st_size / 1048576:.2f} MB) — مفيش توليد صوت هنا")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ar", "24000", "-ac", "1", "story.mp3"],
        check=True,
    )
    if not Path("story.mp3").is_file() or Path("story.mp3").stat().st_size == 0:
        raise SystemExit("❌ تحويل ملف الصوت لـstory.mp3 فشل")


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


_use_supplied_audio()

normalize_loudness("story.mp3")

audio_clip = AudioFileClip("story.mp3")
target_duration = audio_clip.duration
print(f"مدة الصوت: {target_duration:.1f} ثانية")
# [produce-episode] Continue rendering with the actual generated audio duration.
print("تم تجاوز فحص الحد الأدنى والأقصى لمدة الحلقة؛ سيتم متابعة الرندر بالمدة الصوتية الفعلية.")


def fetch_pexels_clips(keywords, need_duration, max_clips=5):
    from story_cards import is_safe_visual  # imported here: the module-level import runs later in the flow
    headers = {"Authorization": PEXELS_KEY}
    clips = []
    used_ids = set()
    total = 0.0
    attempt = 0
    max_attempts = len(keywords) * 30
    while total < need_duration and attempt < max_attempts and len(clips) < max_clips:
        kw = keywords[attempt % len(keywords)]
        attempt += 1
        try:
            resp = requests.get(
                "https://api.pexels.com/videos/search",
                headers=headers,
                params={"query": kw, "orientation": "landscape", "per_page": 15, "size": "medium"},
                timeout=30,
            )
            resp.raise_for_status()
            videos = resp.json().get("videos", [])
            if not videos:
                continue
            video = None
            for candidate in videos:
                vid = candidate.get("id")
                if vid in used_ids:
                    continue
                if not is_safe_visual(kw, candidate.get("url")):
                    print(f"  - مقطع مرفوض (مشهد مش متأكد منه أو فيه معبد/أثر/سائح): {candidate.get('url')}")
                    continue
                video = candidate
                break
            if video is None:
                continue
            used_ids.add(video.get("id"))
            files = [f for f in video["video_files"] if f.get("width")]
            files.sort(key=lambda f: f["width"])
            chosen = next((f for f in files if 480 <= f["width"] <= 1080), files[-1])
            fname = f"clip_{len(clips)}.mp4"
            r = requests.get(chosen["link"], timeout=60)
            with open(fname, "wb") as f:
                f.write(r.content)
            c = VideoFileClip(fname)
            total += c.duration
            c.close()
            clips.append(fname)
        except Exception as e:
            print(f"تخطي مقطع بسبب: {e}")
            print(f"  - الكلمة/المشهد: {kw} | المحاولة: {attempt} | المقاطع المحمّلة: {len(clips)}")
            _tb = traceback.format_exc().strip().splitlines()[-3:]
            for _line in _tb:
                print(f"  stderr: {_line}")
            continue
    return clips


clip_files = fetch_pexels_clips(keywords, 30, max_clips=5)
print(f"تم تحميل {len(clip_files)} مقطع فيديو")

video_clips_paths = clip_files

# الكروت بتتبني قبل أي رندر: كاجل كمان بيرندرها، مش الستوك بس.
from story_cards import (build_cards, card_texts_from_notes, card_texts_from_script,
                            card_timeline)

card_texts = []
_script_path = episode.get("script_path") if isinstance(episode, dict) else None
if _script_path and Path(_script_path).is_file():
    card_texts = card_texts_from_notes(Path(_script_path).read_text(encoding="utf-8"))
card_style = None
if card_texts:
    card_style = "number"
    print(f"كروت من قايمة ملاحظات المونتاج: {len(card_texts)} كارت")
else:
    card_texts = card_texts_from_script(story_text)
    print("مفيش قايمة كروت في الملاحظات — الكروت هتتقسم من السرد")
# الكارت بيظهر في اللحظة اللي رقمه بيتقال فيها، وبعدها ترجع الصورة.
_script_raw = ""
if _script_path and Path(_script_path).is_file():
    _script_raw = Path(_script_path).read_text(encoding="utf-8")
_word_times = None
_words_path = Path("narration_words.json")
if _words_path.is_file():
    try:
        _word_times = json.loads(_words_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ توقيت الكلمات مش مقروء: {exc}")
card_plan = card_timeline(card_texts, _script_raw or story_text, target_duration,
                          word_times=_word_times)
# الكروت اللي اتدمجت بقت كارت واحد، فبنرندر من التايم لاين نفسه.
card_texts = [item["text"] for item in card_plan]
card_files = build_cards(card_texts, "cards", style=card_style)
print(f"اتعملت {len(card_files)} كارت نصي للهوية")

try:
    from kaggle_client import render_video_via_kaggle
    kaggle_success = render_video_via_kaggle(
        audio_path="story.mp3",
        clip_files=video_clips_paths,
        card_files=card_files,
        card_timeline=card_plan,
        target_duration=target_duration,
        output_path="story.mp4",
    )
except Exception as e:
    print(f"⚠️ تخطي Kaggle بسبب خطأ غير متوقع: {e}")
    kaggle_success = False

if not kaggle_success:
    print("↩️ هنكمل الرندر محليًا (Kaggle مش متاح أو فشل)...")
    from story_cards import is_safe_visual

    usable_clips = [VideoFileClip(path).resized(width=1280) for path in clip_files[:5]]
    print(f"كروت: {len(card_plan)} من {len(card_files)} | مقاطع: {len(usable_clips)}")

    def _fill_local(need):
        parts, total, k = [], 0.0, 0
        while total < need - 1e-3:
            if usable_clips:
                clip = usable_clips[k % len(usable_clips)]
                take = min(clip.duration, need - total)
                try:
                    parts.append(clip.subclipped(0, take))
                except AttributeError:
                    parts.append(clip.subclip(0, take))
            else:
                parts.append(ColorClip((1280, 720), color=(4, 8, 13)).with_duration(need - total))
                take = need - total
            total += take
            k += 1
        return concatenate_videoclips(parts, method="chain")

    segments = []
    cursor = 0.0
    for item in card_plan:
        start, dur = float(item["start"]), float(item["duration"])
        if start > cursor + 0.05:
            segments.append(_fill_local(start - cursor))
        segments.append(ImageClip(card_files[item["index"]]).with_duration(dur))
        cursor = start + dur
    if cursor < target_duration:
        segments.append(_fill_local(target_duration - cursor))
    final_video = concatenate_videoclips(segments, method="chain").subclipped(0, target_duration)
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
save_json(
    STATE_PATH,
    {
        "status": "rendered",
        "video": "story.mp4",
        "metadata": METADATA_PATH,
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
import re
import unicodedata

LEDGER = "published_titles.txt"


def norm_title(value: str) -> str:
    """توحيد عربي كامل: همزات، تاء مربوطة، ياء، تشكيل، تطويل، أرقام، ترقيم."""
    s = unicodedata.normalize("NFKC", value or "")
    s = s.replace("\u0623", "\u0627").replace("\u0625", "\u0627").replace("\u0622", "\u0627")
    s = s.replace("\u0649", "\u064a").replace("\u0629", "\u0647")
    s = s.replace("\u0624", "\u0648").replace("\u0626", "\u064a")
    s = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", s)
    s = s.translate(str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669",
                                  "0123456789"))
    s = re.sub(r"[^\w\u0600-\u06FF]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().casefold()


def ledger_titles() -> set:
    try:
        with open(LEDGER, encoding="utf-8") as fh:
            return {norm_title(line) for line in fh if line.strip()}
    except FileNotFoundError:
        return set()


def record_title(title: str) -> None:
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(title.strip() + "\n")


def channel_titles(yt) -> dict:
    """سجل دائم + قائمة الرفع كاملة. أي فشل في القائمة = استثناء (fail closed)."""
    titles = {key: {"title": key, "id": ""} for key in ledger_titles()}
    uploads = (
        yt.channels()
        .list(part="contentDetails", mine=True)
        .execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    )
    token = None
    while True:
        page = (
            yt.playlistItems()
            .list(part="snippet", playlistId=uploads, maxResults=50, pageToken=token)
            .execute()
        )
        for item in page.get("items", []):
            snippet = item.get("snippet", {})
            titles[norm_title(snippet.get("title", ""))] = {
                "title": snippet.get("title", ""),
                "id": (snippet.get("resourceId", {}) or {}).get("videoId", ""),
            }
        token = page.get("nextPageToken")
        if not token:
            return titles

PART_RE = re.compile(r"(?:\bpart\b|\bالجزء\b|\bبارت\b|\bج\b)\s*[0-9]+\s*$")


def root_title(value: str) -> str:
    """العنوان من غير رقم الجزء: «... Part 2» و«... Part 1» ليهم نفس الجذر."""
    text = norm_title(value)
    previous = None
    while previous != text:
        previous = text
        text = PART_RE.sub("", text).strip(" |-")
    return text


def duplicate_root_warning(title: str, existing) -> str:
    """سلسلة أجزاء مش تكرار — بس اللوج لازم يقول إن الجذر موجود."""
    root = root_title(title)
    if not root:
        return ""
    for known_norm, info in existing.items():
        if root_title(info["title"]) == root and known_norm != norm_title(title):
            return f"جذر مكرر: {info['title']} — {info.get('id', '')}"
    return ""



existing_titles = channel_titles(youtube)
_root_warning = duplicate_root_warning(video_title[:100], existing_titles)
if _root_warning:
    print(f"::warning::{_root_warning}")
if norm_title(video_title[:100]) in existing_titles:
    print(f"::warning::Title already exists on the channel, skipping upload: {video_title[:100]}")
    episode["disabled"] = True
    episode["disabled_reason"] = "duplicate_title_on_channel"
    save_json(SERIES_MANIFEST_PATH, manifest)
    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
    subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=True)
    subprocess.run(["git", "add", SERIES_MANIFEST_PATH], check=True)
    subprocess.run(["git", "commit", "-m", f"chore: skip episode {episode['episode_number']} (title already on channel)"], check=True)
    subprocess.run(["git", "push"], check=True)
    raise SystemExit(0)

hashtags = "#" + " #".join(["قصص", "قصة", "قصص_عربية", "story"])
AI_DISCLOSURE = "التعليق الصوتي في هذه الحلقة مولّد بالذكاء الاصطناعي، والمشاهد المرئية مواد أرشيفية أو مرخصة."
full_description = f"{description}\n\n{AI_DISCLOSURE}\n\nالمصادر:\n{sources_text}\n\nالحلقة {episode['episode_number']} من سلسلة: {manifest['series_title']}\n\nشاهد الحلقة التالية من قائمة التشغيل: {manifest['playlist_title']}\n\n{hashtags}"

scheduled_publish_at = None
privacy_status = "public"
CAIRO_TZ = timezone(timedelta(hours=2))
if PUBLISH_SLOT:
    try:
        slot_dt = datetime.fromisoformat(PUBLISH_SLOT.replace("Z", "+00:00"))
    except ValueError:
        raise SystemExit(f"::error::صيغة publish_slot غير مفهومة: {PUBLISH_SLOT}")
    if slot_dt.tzinfo is None:
        slot_dt = slot_dt.replace(tzinfo=CAIRO_TZ)
    slot_utc = slot_dt.astimezone(timezone.utc).replace(microsecond=0)
    if slot_utc <= datetime.now(timezone.utc):
        # Never fall back to publishing immediately: that is exactly the burst
        # of uploads this slot exists to prevent.
        raise SystemExit(f"::error::publish_slot في الماضي ({PUBLISH_SLOT})؛ الرفع اتوقف بدل ما ينشر فورًا.")
    scheduled_publish_at = slot_utc.isoformat().replace("+00:00", "Z")
    privacy_status = "private"
    print(f"🗓️ الرفع مجدول: {scheduled_publish_at} (private لحد الميعاد)")
elif PUBLISH_DELAY_MINUTES > 0:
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
        # YouTube altered/synthetic content disclosure: the narration is TTS.
        "containsSyntheticMedia": True,
        **({"publishAt": scheduled_publish_at} if scheduled_publish_at else {}),
    },
}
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

try:
    response = request.execute()
except Exception as upload_exc:
    if "containsSyntheticMedia" not in str(upload_exc):
        raise
    print(
        "::warning::YouTube rejected status.containsSyntheticMedia; retrying without the API flag. "
        "The description still discloses that the narration is synthetic."
    )
    upload_body["status"].pop("containsSyntheticMedia", None)
    response = youtube.videos().insert(
        part="snippet,status", body=upload_body, media_body=MediaFileUpload("story.mp4")
    ).execute()
video_id = response.get("id")
if not video_id:
    raise RuntimeError("YouTube upload returned no video ID; episode remains locked to prevent duplicate uploads.")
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
try:
    record_title(video_title[:100])
except Exception as exc:  # noqa: BLE001
    print(f"⚠️ مش قادر أكتب سجل العناوين: {exc}")
if scheduled_publish_at:
    episode["published"] = False
    episode["upload_status"] = "scheduled"
    episode["scheduled_publish_at"] = scheduled_publish_at
else:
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
