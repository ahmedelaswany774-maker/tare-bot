"""Tests for scripts/llm_fallback.py (no network: requests.post is stubbed)."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import llm_fallback  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


GEMINI_OK = FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": "من Gemini"}]}}]})
GEMINI_429 = FakeResponse(429, {}, "RESOURCE_EXHAUSTED: quota exceeded for generate_content_free_tier_requests")
GEMINI_400 = FakeResponse(400, {}, "invalid argument: bad schema")
NVIDIA_OK = FakeResponse(200, {"choices": [{"message": {"content": "من NVIDIA"}}]})


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key"}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_429_falls_back_to_nvidia(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            return GEMINI_429 if "generativelanguage" in url else NVIDIA_OK

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            text = llm_fallback.generate(
                "اكتب", model="gemini-2.5-flash", api_key="k",
                generation_config={"temperature": 0.6, "maxOutputTokens": 128},
            )
        self.assertEqual(text, "من NVIDIA")
        self.assertEqual(len(calls), 2)
        self.assertIn("integrate.api.nvidia.com", calls[1])

    def test_400_is_raised_not_fallen_back(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            return GEMINI_400

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            with self.assertRaises(Exception):
                llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertEqual(len(calls), 1, "400 must not reach NVIDIA")

    def test_no_key_means_gemini_only(self):
        with mock.patch.dict(os.environ, {"NVIDIA_API_KEY": ""}, clear=False):
            with mock.patch.object(llm_fallback.requests, "post", return_value=GEMINI_429):
                with self.assertRaises(RuntimeError) as ctx:
                    llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertIn("quota exhausted", str(ctx.exception).lower())

    def test_success_does_not_touch_nvidia(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            return GEMINI_OK

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            text = llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertEqual(text, "من Gemini")
        self.assertEqual(len(calls), 1)



    # ── إضافات ES-046 بعد مراجعة ٢٤ ديسمبر ٢٠٢٦ ٨:١٨ م ─────────────────
    def test_400_with_quota_word_is_raised_not_fallen_back(self):
        """**الثقب اللى كان مفتوح:** كلمة «quota» فى جسم 400 مش حصة — خطأ إعداد."""
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            return FakeResponse(400, {}, "Quota project billing not enabled")

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            with self.assertRaises(Exception):
                llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertEqual(len(calls), 1, "400 فيه كلمة quota مايوصلش NVIDIA")

    def test_401_with_quota_word_is_raised_not_fallen_back(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            return FakeResponse(401, {}, "x-quota-remaining: 0")

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            with self.assertRaises(Exception):
                llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertEqual(len(calls), 1)

    def test_403_resource_exhausted_falls_back(self):
        """403 بـRESOURCE_EXHAUSTED حصة حقيقية عند جوجل — بتقع على NVIDIA."""
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            if "generativelanguage" in url:
                return FakeResponse(403, {}, '{"error":{"status":"RESOURCE_EXHAUSTED"}}')
            return NVIDIA_OK

        with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
            text = llm_fallback.generate("اكتب", model="gemini-2.5-flash", api_key="k")
        self.assertEqual(text, "من NVIDIA")
        self.assertEqual(len(calls), 2)

    def test_daily_quota_does_not_burn_retries(self):
        """الحصة اليومية مش هتتحل بالانتظار ⇒ fallback على طول، صفر نوم."""
        slept, calls = [], []

        def fake_post(url, **kwargs):
            calls.append(url)
            if "generativelanguage" in url:
                return FakeResponse(429, {}, "RESOURCE_EXHAUSTED: generate_content_free_tier_requests per day")
            return NVIDIA_OK

        with mock.patch.object(llm_fallback.time, "sleep", side_effect=slept.append):
            with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
                text = llm_fallback.generate(
                    "اكتب", model="gemini-2.5-flash", api_key="k",
                    retry_delays=(5, 10, 15),
                )
        self.assertEqual(text, "من NVIDIA")
        self.assertEqual(slept, [], "مفيش نوم على حصة يومية")
        self.assertEqual(len(calls), 2)

    def test_last_failure_decides_not_the_first(self):
        """ConnectionError ثم 429 ⇒ الحكم للـ429 (آخر فشل) ⇒ fallback."""
        import requests as _rq
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                raise _rq.ConnectionError("network down")
            if "generativelanguage" in url:
                return FakeResponse(429, {}, "RESOURCE_EXHAUSTED")
            return NVIDIA_OK

        with mock.patch.object(llm_fallback.time, "sleep", side_effect=lambda s: None):
            with mock.patch.object(llm_fallback.requests, "post", side_effect=fake_post):
                text = llm_fallback.generate(
                    "اكتب", model="gemini-2.5-flash", api_key="k", retry_delays=(0,),
                )
        self.assertEqual(text, "من NVIDIA")

if __name__ == "__main__":
    unittest.main()
