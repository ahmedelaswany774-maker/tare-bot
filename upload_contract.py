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

# **سكيما للبروفينانس، مش مفتاح واحد** (main، ٢١ ديسمبر ٢٠٢٦ ٣:٠٠ م): «مفيش مفتاح
# واحد بيتفحص = المفاتيح التانية بتتكتب بأى حاجة». وكان فيه **كاتبين مختلفين بنفس اسم
# الملف وبمخططين مختلفين**: `tarebot/voice_chatterbox.py` بيكتب `model`/`revision`،
# وحزمة `pkg_taqni_battery` بتكتب `model_id`/`checkpoint`/`reference_duration_s`.
# والـcontract كان بيفحص `voice_engine` بس ⇒ الاتنين بيعدّوا والفرق بيضيع.
# **سكيما مش معروفة ⇒ رفض**، مش «افتراضى».
VOICE_SCHEMAS = {
    # tarebot/voice_chatterbox.py::provenance()
    'chatterbox_v1': ['voice_engine', 'model', 'revision', 'reference_sha256',
                      'exaggeration', 'cfg_weight'],
    # حزمة الصوت (pkg_taqni_battery)
    'pkg_v1': ['voice_engine', 'model_id', 'checkpoint', 'reference_sha256',
               'reference_duration_s'],
}
# الحقل اللى مفيش فيه قيمة بس **مسجّل إنه مش مسجّل** بيعدّى — بشرط إنه مذكور بالاسم
# فى `unrecorded`. «مش معروف» بلا اسم = ناقص، مش مسجّل (main ٢١ ديسمبر ٣:٠٠ م).

def _schema_of(prov):
    """(اسم السكيما, مصدر القرار). سكيما مش معروفة ⇒ (None, سبب)."""
    declared = str(prov.get('schema') or '').strip()
    if declared:
        if declared in VOICE_SCHEMAS:
            return declared, 'declared'
        return None, 'schema=%r مش معروفة — السكيمات المعروفة %s' % (
            declared, sorted(VOICE_SCHEMAS))
    # بلا `schema` مكتوبة: نستنتج من المفاتيح، ولو مش واضح ⇒ رفض
    if 'model_id' in prov or 'checkpoint' in prov:
        return 'pkg_v1', 'inferred'
    if 'model' in prov or 'revision' in prov:
        return 'chatterbox_v1', 'inferred'
    return None, 'مفيش `schema` ومفيش مفاتيح تعرّف الشكل'


def _missing(prov, schema):
    """المفاتيح الناقصة. الفاضى ناقص، و`None` ناقص إلا لو مذكور فى `unrecorded`."""
    unrec = prov.get('unrecorded') or []
    if isinstance(unrec, str):
        unrec = [unrec]
    out = []
    for k in VOICE_SCHEMAS[schema]:
        v = prov.get(k)
        if isinstance(v, str) and v.strip():
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            continue
        if v is None and k in unrec:
            continue
        out.append(k)
    return out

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

    # ٢ب) السكيما ومفاتيحها (main، ٢١ ديسمبر ٣:٠٠ م)
    schema, how = _schema_of(prov)
    if schema is None:
        raise SystemExit("VOICE_PROVENANCE_SCHEMA: %s => مفيش نشر." % how)
    miss = _missing(prov, schema)
    if miss:
        raise SystemExit(
            "VOICE_PROVENANCE_INCOMPLETE: سكيما %s ناقصة %s => مفيش نشر. "
            "(الحقل اللى مش مسجّل يتكتب null + اسمه فى `unrecorded`)"
            % (schema, miss))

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
    _STATE['schema'] = schema
    _STATE['schema_source'] = how
    print("سكيما البروفينانس: %s (%s) · المفاتيح %s" % (schema, how, VOICE_SCHEMAS[schema]))
    return True


def insert_request(youtube, **kwargs):
    """**الباب الوحيد** لـ`videos().insert`. لو العقد ماتناداش ⇒ مفيش رفع."""
    if not _STATE['passed']:
        raise SystemExit("UPLOAD_CONTRACT_NOT_CALLED: require_before_insert ماتنادتش — "
                         "مفيش رفع من غير الخمس بوابات.")
    return youtube.videos().insert(**kwargs)
