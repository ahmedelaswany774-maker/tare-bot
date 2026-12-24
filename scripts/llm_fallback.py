"""Gemini with an NVIDIA NIM fallback for quota exhaustion.

One place that calls Gemini exactly the way the pipelines already do, and, when
Gemini is out of quota or capacity, asks NVIDIA NIM (OpenAI-compatible free
tier) instead of letting the run die.

Fallback fires ONLY on:
    HTTP 429, HTTP 503, or a body containing RESOURCE_EXHAUSTED / quota markers.

Every other failure (400, 401, 403, 404, 500, bad JSON, empty reply) is raised
as-is, so a real defect never hides behind the fallback.

Environment:
    NVIDIA_API_KEY   enables the fallback. Absent => Gemini only, as today.
    NVIDIA_MODEL     default nvidia/nemotron-3-nano-omni-30b-a3b-reasoning
    NVIDIA_BASE_URL  default https://integrate.api.nvidia.com/v1

Log line on every switch:
    llm_fallback: gemini->nvidia reason=429
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"

QUOTA_STATUS = {429, 503}
# **الحصة اليومية** — انتظارها مش هيحلّها: تقصير الطريق للـfallback على طول.
DAILY_QUOTA_MARKERS = ("generate_content_free_tier_requests", "per day", "per-day",
                       "daily limit", "quota exceeded")
# **403 مش 429**: جوجل بترجّع `RESOURCE_EXHAUSTED` أحيانًا على 403. الشرط ده وحده —
# مفيش كلمة «quota» على أى كود تانى، لأن `400 Quota project billing not enabled` هو
# **خطأ إعداد** مش حصة، وكان هيعدّى على NVIDIA ويخفى نفسه.
QUOTA_403_MARKERS = ("resource_exhausted",)


def nvidia_enabled() -> bool:
    """True when NVIDIA_API_KEY is configured."""
    return bool(os.getenv("NVIDIA_API_KEY", "").strip())


def _is_quota_failure(status_code: int, body: str) -> bool:
    """الحصة بس: 429 · 503 · و403 اللى جسمها `RESOURCE_EXHAUSTED`.

    **مش أى جسم فيه كلمة «quota»** (main، ٢٤ ديسمبر ٢٠٢٦ ٨:١٨ م). اتقاس حى: 400 فيه
    `Quota project billing not enabled` و401 فيه `x-quota-remaining: 0` كانوا بيتحولوا
    على NVIDIA — يعنى خطأ إعداد حقيقى بيتخفى ورا «الحصة خلصت».
    """
    if status_code in QUOTA_STATUS:
        return True
    if status_code == 403:
        lowered = (body or "").lower()
        return any(marker in lowered for marker in QUOTA_403_MARKERS)
    return False


def _is_daily_quota(status_code: int, body: str) -> bool:
    """429 بتاع الحصة اليومية — الاستمرار فى المحاولة مش هيحلّه."""
    if status_code != 429:
        return False
    lowered = (body or "").lower()
    return any(marker in lowered for marker in DAILY_QUOTA_MARKERS)


def _call_gemini(model: str, api_key: str, payload: dict, timeout: int) -> requests.Response:
    url = GEMINI_URL.format(model=model)
    return requests.post(url, params={"key": api_key}, json=payload, timeout=timeout)


def _call_nvidia(prompt: str, *, temperature: float, max_tokens: int,
                 json_mode: bool, timeout: int) -> str:
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY غير مضبوط؛ الـfallback مقفول.")

    base_url = os.getenv("NVIDIA_BASE_URL", DEFAULT_NVIDIA_BASE_URL).rstrip("/")
    model = os.getenv("NVIDIA_MODEL", DEFAULT_NVIDIA_MODEL)

    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    response = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(f"NVIDIA HTTP {response.status_code}: {response.text[:300]}")

    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"NVIDIA returned no choices: {json.dumps(data, ensure_ascii=False)[:300]}")
    message = choices[0].get("message") or {}
    text = (message.get("content") or "").strip()
    if not text:
        # Some Nemotron models put the whole answer in reasoning_content.
        text = (message.get("reasoning_content") or "").strip()
    if not text:
        raise RuntimeError("NVIDIA returned an empty message.")
    return text


def generate(
    prompt: str,
    *,
    model: str,
    api_key: str,
    generation_config: dict | None = None,
    timeout: int = 120,
    retry_delays: tuple[int, ...] = (),
) -> str:
    """Call Gemini, and on quota/capacity exhaustion answer from NVIDIA instead.

    ``retry_delays`` keeps each caller's existing backoff: the same number of
    Gemini attempts, with the same waits, before the fallback is used.

    Returns the reply text. Raises the original error for anything that is not a
    quota/capacity failure.
    """
    config = dict(generation_config or {})
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": config,
    }
    json_mode = config.get("responseMimeType") == "application/json"
    temperature = float(config.get("temperature", 0.6))
    max_tokens = int(config.get("maxOutputTokens", 4096))

    attempts = len(retry_delays) + 1
    last_status = None
    last_body = ""
    # **آخر فشل هو اللى يحكم** (main، ٢٤ ديسمبر ٢٠٢٦ ٨:١٨ م): لو آخر محاولة 429 واللى
    # قبلها `ConnectionError`، الحكم للـ429 — مش لأول خطأ شافه الكود.
    last_kind = None          # 'quota' | 'network'
    last_exc: Exception | None = None

    for attempt in range(attempts):
        try:
            response = _call_gemini(model, api_key, payload, timeout)
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_kind, last_exc = 'network', exc
            if attempt + 1 < attempts:
                time.sleep(retry_delays[attempt])
                continue
            break

        if response.status_code == 200:
            return _extract_gemini_text(response)

        last_status, last_body = response.status_code, response.text
        last_kind, last_exc = 'quota', None
        if _is_quota_failure(response.status_code, response.text):
            # **الحصة اليومية مش هتتحل بالانتظار** (main، ٨:١٨ م): «متخلّيش التشغيل ينام
            # دقايق على خطأ معروف إنه مش هيتحل بالانتظار.» ⇒ الطريق للـfallback على طول.
            if _is_daily_quota(response.status_code, response.text):
                break
            if attempt + 1 < attempts:
                time.sleep(retry_delays[attempt])
                continue
            break
        # Not a quota problem: a real error, surface it untouched.
        response.raise_for_status()
        raise RuntimeError(f"Gemini HTTP {response.status_code}: {response.text[:300]}")

    if last_kind == 'network' and last_exc is not None:
        raise last_exc

    if not nvidia_enabled():
        raise RuntimeError(
            f"Gemini quota exhausted (HTTP {last_status}) and NVIDIA fallback is off: {last_body[:300]}"
        )

    text = _call_nvidia(
        prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        timeout=timeout,
    )
    # **اللوج بعد ما النداء يرجع** (main، ٢٤ ديسمبر ٢٠٢٦ ٨:١٨ م): «لوج بيكدب أسوأ من
    # مفيش لوج.» قبل كده كان بيطبع `gemini->nvidia` قبل النداء، فلو NVIDIA نفسها فشلت
    # السجل كان بيقول إن التحويل حصل.
    print(f"llm_fallback: gemini->nvidia reason={last_status}", flush=True)
    return text


def _extract_gemini_text(response: requests.Response) -> str:
    data = response.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {json.dumps(data.get('promptFeedback', {}), ensure_ascii=False)[:300]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "\n".join(part.get("text", "") for part in parts if part.get("text")).strip()
    if not text:
        raise RuntimeError("Gemini returned an empty reply.")
    return text


def nvidia_generate(prompt: str, *, temperature: float = 0.6, max_tokens: int = 4096,
                    json_mode: bool = False, timeout: int = 180, reason: str = "quota") -> str:
    """NVIDIA-only call, for call sites that keep their own Gemini retry loop."""
    text = _call_nvidia(prompt, temperature=temperature, max_tokens=max_tokens,
                        json_mode=json_mode, timeout=timeout)
    print(f"llm_fallback: gemini->nvidia reason={reason}", flush=True)
    return text
