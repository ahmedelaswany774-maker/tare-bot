# -*- coding: utf-8 -*-
"""voice_chatterbox.py — صوت أحمد المستنسخ (Chatterbox NAMAA Egyptian) لـ tare-bot.

**المنقول من `taqni-factory/tech_bot.py`** (main، ٢٠ ديسمبر ٨:٥٣ ص): «انقل مسار Chatterbox
من taqni-factory لـtare-bot بنفس البوابة: voice_engine مسمّى، ومفيش افتراضى صامت.»

**ليه:** `tare-bot` مكان فيه Chatterbox خالص — الافتراضى كان `fish`، و`edge` كان بيدشّن من
`whatsapp_webhook.py`. **يعنى كل حلقة (قصص · جدو · الملف ٧١) بصوت Fish.** وشروط Fish المجانية
«non-commercial use only»، والقناة مرخّصة للربح ⇒ مشكلة ترخيص مش مسألة ذوق.

**الثوابت مقفولة على نفس اللى فى taqni-factory** — نفس الموديل ونفس الـrevision ونفس الكليب
ونفس المعاملات، عشان الصوت يطلع نفس الصوت مش «قريب منه».
"""
import os
import subprocess

VOICE_ENGINE_REQUIRED = "chatterbox_cloned"
VOICE_ENGINE_ACCEPTED = {"chatterbox", "chatterbox_cloned"}

CHATTERBOX_MODEL = os.getenv("CHATTERBOX_MODEL", "NAMAA-Space/NAMAA-Egyptian-TTS").strip()
CHATTERBOX_REVISION = os.getenv("CHATTERBOX_REVISION", "bee585b6bc3a3180e257f57d5fd84fa14c31db83").strip()
CHATTERBOX_DEVICE = os.getenv("CHATTERBOX_DEVICE", "cpu").strip()
CHATTERBOX_EXAGGERATION = float(os.getenv("CHATTERBOX_EXAGGERATION", "0.7"))
CHATTERBOX_CFG_WEIGHT = float(os.getenv("CHATTERBOX_CFG_WEIGHT", "0.5"))
CHATTERBOX_REF = os.getenv("TTS_REF", os.path.join("voices", "ref12.flac")).strip()

# ٢٤kHz من الموديل، والماستر ٤٨kHz — الرقمين مقاسين، مش تقدير.
MODEL_SR = 24000
OUT_SR = 48000
MIN_AUDIO_SECONDS = 0.3
PEAK_CEILING_DB = -1.5


def require_cloned_engine(value):
    """بوابة: أى محرك مش مستنسخ ⇒ رفض بالاسم، مش تحذير."""
    v = str(value or "").strip().lower()
    if v not in VOICE_ENGINE_ACCEPTED:
        raise SystemExit(
            "VOICE_ENGINE_GATE: refusing to render, voice_engine=%r. "
            "Only %s are allowed; fish/edge/xtts are not Ahmed's voice."
            % (v or "unset", sorted(VOICE_ENGINE_ACCEPTED)))
    return v


def _dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip() or 0)


def _peak_db(path):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "volumedetect",
                          "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    for line in out.splitlines():
        if "max_volume:" in line:
            return float(line.split("max_volume:")[1].replace("dB", "").strip())
    raise RuntimeError("مش قادر أقيس مستوى الذروة فى %s" % path)


def load_model():
    """الأوزان الأساسية من from_pretrained، وأوزان NAMAA بـload_state_dict — مش بريبو id.

    (نفس طريقة ES-042 فى taqni-factory: تمرير repo id لـfrom_pretrained مابيحمّلش NAMAA.)
    """
    from huggingface_hub import snapshot_download
    from safetensors.torch import load_file
    from chatterbox import mtl_tts

    ck = snapshot_download(repo_id=CHATTERBOX_MODEL, revision=CHATTERBOX_REVISION)
    model = mtl_tts.ChatterboxMultilingualTTS.from_pretrained(device=CHATTERBOX_DEVICE)
    model.t3.load_state_dict(load_file(ck + "/t3_mtl23ls_v2.safetensors", device=CHATTERBOX_DEVICE))
    model.t3.to(CHATTERBOX_DEVICE).eval()
    print("[chatterbox] %s@%s on %s ref=%s" % (CHATTERBOX_MODEL, CHATTERBOX_REVISION[:8],
                                               CHATTERBOX_DEVICE, CHATTERBOX_REF))
    return model


def synthesize(model, text, out_path):
    """سطر واحد عبر chatterbox ⇒ wav 48k mono PCM24، بعد قص الصمت وضبط السقف.

    model.sr = 24000. من غير الـresample كل سطر بيطلع أبطأ وأوطى — مش اختيارى.
    """
    import soundfile as sf
    import torchaudio

    if not os.path.exists(CHATTERBOX_REF):
        raise RuntimeError("كليب المرجع مش موجود: %s (صوته هو الصوت؛ غيابه = صوت تانى)" % CHATTERBOX_REF)

    wav = model.generate(text, language_id="ar", exaggeration=CHATTERBOX_EXAGGERATION,
                         cfg_weight=CHATTERBOX_CFG_WEIGHT, audio_prompt_path=CHATTERBOX_REF)
    a = wav.detach().cpu().float()
    if a.dim() == 2:
        a = a.squeeze(0)
    x = torchaudio.functional.resample(a, model.sr, OUT_SR).numpy()
    raw = out_path + ".raw.wav"
    sf.write(raw, x, OUT_SR, subtype="PCM_24")
    _post(raw, out_path)
    os.remove(raw)
    return out_path


def _post(raw_path, out_path):
    """قص صمت عند -٤٥dB، fade ٥ms، سقف -1.5dBFS بالخفض بس. مفيش limiter ولا loudnorm:
    المرجع متظبط أصلاً، والـlimiter بيلوّن الصوت."""
    trimmed = raw_path + ".trim.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", raw_path, "-af",
         "silenceremove=start_periods=1:start_duration=0:start_threshold=-45dB:detection=peak,"
         "areverse,"
         "silenceremove=start_periods=1:start_duration=0:start_threshold=-45dB:detection=peak,"
         "areverse",
         "-ar", str(OUT_SR), "-ac", "1", trimmed],
        check=True)
    d = _dur(trimmed)
    if d <= MIN_AUDIO_SECONDS:
        raise RuntimeError("سطر رجع صامت بعد القص (%.2f ثانية)" % d)
    peak = _peak_db(trimmed)
    fade_out = max(d - 0.005, 0.0)
    af = "afade=t=in:st=0:d=0.005,afade=t=out:st=%.3f:d=0.005" % fade_out
    if peak > PEAK_CEILING_DB:
        af += ",volume=%.2fdB" % (PEAK_CEILING_DB - peak)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", trimmed, "-af", af,
                    "-ar", str(OUT_SR), "-ac", "1", out_path], check=True)
    os.remove(trimmed)
    return out_path


def provenance():
    """إثبات كل سطر: المحرك + الموديل + الـrevision + بصمة الكليب + المعاملات."""
    import hashlib
    sha = None
    if os.path.exists(CHATTERBOX_REF):
        sha = hashlib.sha256(open(CHATTERBOX_REF, "rb").read()).hexdigest()
    return {"voice_engine": VOICE_ENGINE_REQUIRED, "model": CHATTERBOX_MODEL,
            "revision": CHATTERBOX_REVISION, "reference_sha256": sha,
            "exaggeration": CHATTERBOX_EXAGGERATION, "cfg_weight": CHATTERBOX_CFG_WEIGHT}
