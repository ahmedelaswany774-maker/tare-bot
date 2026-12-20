#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""upload_contract — الحماية **استدعاء**، مش ترتيب سطور.

**main، ٢٠ ديسمبر ١٠:٣٢ ص:** «الحماية بالترتيب فى الملف مش حماية، ده اتفاق. والحماية اللى
بتتشال بنقل سطر مش بوابة.» و«اختبار الحقن يتحوّل على الدالة — مش على نص الملف.»

**قبل كده:** الخمس بوابات الإلزامية كانت `raise SystemExit` مكتوبة سطر بسطر فوق
`youtube.videos().insert(...)` فى `story_youtube_uploader.py`. **اللى بيمنع الرفع كان
مكان السطر فى الملف** — أى إعادة ترتيب بتشيل الحماية من غير ما حد ياخد باله.

**دلوقتى:** `require_before_insert(env)` بتعمل الخمسة، و`insert_request()` هى الباب الوحيد
لـ`videos().insert` — **وبترفض لو `require_before_insert` ماتنادتش.**
يعنى **حذف الاستدعاء بيمنع الرفع** بدل ما يسيبه يعدّى.

الخمسة (main، ١٠:٣٢ ص): `VOICE_PROVENANCE_MISSING` · `VOICE_ENGINE_GATE` ·
`VOICE_REF_MISMATCH` · `AI_DISCLOSURE_MISSING` · `DESCRIPTION_CLAIMS_GATE_FAIL`.
"""
import json, os, shutil, subprocess, sys

MANDATORY = [
    'VOICE_PROVENANCE_MISSING',
    'VOICE_ENGINE_GATE',
    'VOICE_REF_MISMATCH',
    'AI_DISCLOSURE_MISSING',
    'DESCRIPTION_CLAIMS_GATE_FAIL',
]

VOICE_ENGINES_OK = ('chatterbox', 'chatterbox_cloned')
EXPECTED_REF_SHA256 = '0c1e779fa64d7a712ef7d55dd5ff2abadfd8bae247dc23dad1458f789c697afe'

_STATE = {'passed': False, 'checks': []}


def reset():
    _STATE['passed'] = False
    _STATE['checks'] = []


def state():
    return dict(_STATE)


def require_before_insert(env):
    """الخمسة الإلزامية. بترفع `SystemExit` بالاسم زى الأول بالحرف، وبتحط `_STATE['passed']`."""
    reset()
    env = env or {}

    # ١) مصدر الصوت موجود
    wav_dir = env.get('wav_dir')
    prov_path = env.get('prov_path') or 'voice_provenance.json'
    if wav_dir:
        pkg_prov = os.path.join(wav_dir, os.path.basename(prov_path))
        if not os.path.exists(pkg_prov):
            raise SystemExit("VOICE_PROVENANCE_MISSING: الباكدج %s مالوش voice_provenance.json — "
                             "«مش متاح» != «chatterbox» => مفيش نشر." % wav_dir)
        shutil.copyfile(pkg_prov, prov_path)
    try:
        prov = json.load(open(prov_path, encoding='utf-8'))
    except Exception as e:  # noqa: BLE001
        raise SystemExit("VOICE_PROVENANCE_UNREADABLE: %s (%s) => مفيش نشر." % (prov_path, e))

    # ٢) المحرك
    engine = str(prov.get('voice_engine') or '').strip().lower()
    if engine not in VOICE_ENGINES_OK:
        raise SystemExit("VOICE_ENGINE_GATE: المصدر بيقول voice_engine=%r — المسموح %s => مفيش نشر."
                         % (engine or 'unset', list(VOICE_ENGINES_OK)))

    # ٣) بصمة الكليب
    if prov.get('reference_sha256') != EXPECTED_REF_SHA256:
        raise SystemExit("VOICE_REF_MISMATCH: بصمة الكليب %r مش %s => مفيش نشر."
                         % (prov.get('reference_sha256'), EXPECTED_REF_SHA256))
    print("مصدر الصوت متحقق: %s · %s · ref=%s" % (engine, prov.get('model'), EXPECTED_REF_SHA256[:12]))

    # ٤) الإفصاح فى الوصف
    description = str(env.get('description') or '')
    disclosure = env.get('ai_disclosure')
    if disclosure is None or disclosure not in description:
        raise SystemExit("AI_DISCLOSURE_MISSING: سطر الإفصاح مش فى الوصف — مفيش رفع.")

    # ٥) بوابة الوصف
    desc_gate = env.get('desc_gate')
    spoken = env.get('spoken_path')
    if not desc_gate or not os.path.exists(desc_gate):
        raise SystemExit("DESCRIPTION_CLAIMS_GATE_FAIL rc=3 — بوابة الوصف مش موجودة (%r)" % desc_gate)
    run = subprocess.run([sys.executable, desc_gate, '--text', description,
                          '--srt', spoken or '', '--json'], capture_output=True, text=True)
    print("🧾 description_claims_gate rc=%d" % run.returncode)
    print((run.stdout or '').strip()[:2000])
    if run.returncode != 0:
        print("::error::DESCRIPTION_CLAIMS_GATE: الوصف فيه حاجة مش فى الفيديو — مفيش رفع. (%s)"
              % (run.stdout or '').strip()[:300])
        raise SystemExit("DESCRIPTION_CLAIMS_GATE_FAIL rc=%d" % run.returncode)

    _STATE['passed'] = True
    _STATE['checks'] = list(MANDATORY)
    return True


def insert_request(youtube, **kwargs):
    """**الباب الوحيد** لـ`videos().insert`. لو العقد ماتناداش ⇒ مفيش رفع."""
    if not _STATE['passed']:
        raise SystemExit("UPLOAD_CONTRACT_NOT_CALLED: require_before_insert ماتنادتش — "
                         "مفيش رفع من غير الخمس بوابات.")
    return youtube.videos().insert(**kwargs)
