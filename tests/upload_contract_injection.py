#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""upload_contract_injection — حقن على **دالة** العقد، مش على نص الملف.

**main، ٢٠ ديسمبر ١٠:٣٢ ص:** «اختبار الحقن يتحوّل على الدالة (شيل بوابة من
`require_before_insert` ⇒ `rc≠0`) — مش على نص الملف.» و«اختبار العكس: شيل الاستدعاء كله
من الـuploader ⇒ الرفع يعدّى من غير بوابات. لو عدّى، يبقى الحماية لسه اختيارية.»

**اللى بيتقاس:**
١) البيئة السليمة ⇒ العقد بيعدّى و`insert_request` بتشتغل.
٢) كل واحدة من الخمسة مكسورة ⇒ `SystemExit` باسمها.
٣) `insert_request` من غير ما العقد يتنادى ⇒ `UPLOAD_CONTRACT_NOT_CALLED` (**اختبار العكس**).
٤) الـuploader بينادى العقد **قبل** الـinsert، ومابيناديش `videos().insert` مباشرة.

    python3 tests/upload_contract_injection.py
    python3 tests/upload_contract_injection.py --json
"""
import argparse, ast, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import upload_contract as UC  # noqa: E402

UPLOADER = os.path.join(ROOT, 'story_youtube_uploader.py')
REF = UC.EXPECTED_REF_SHA256


def _env(d, **over):
    """بيئة سليمة على القرص — وبعدها كل اختبار بيكسر حاجة واحدة."""
    prov = os.path.join(d, 'voice_provenance.json')
    # **السكيما كاملة** (main، ٢١ ديسمبر ٣:٠٠ م): العقد بقى بيفحص كل مفاتيح السكيما،
    # فالبيئة السليمة لازم تكون كاملة — وإلا الاختبار بيقيس غياب حقل مش البوابة اللى بيقيسها.
    json.dump({'schema': 'chatterbox_v1', 'voice_engine': 'chatterbox_cloned',
               'model': 'NAMAA-Space/NAMAA-Egyptian-TTS',
               'revision': 'bee585b6bc3a3180e257f57d5fd84fa14c31db83',
               'reference_sha256': REF, 'exaggeration': 0.7, 'cfg_weight': 0.5},
              open(prov, 'w', encoding='utf-8'))
    ok_gate = os.path.join(d, 'gate_ok.py')
    open(ok_gate, 'w', encoding='utf-8').write('import sys\nsys.exit(0)\n')
    spoken = os.path.join(d, 'spoken.txt')
    open(spoken, 'w', encoding='utf-8').write('نص الفيديو\n')
    env = {'wav_dir': None, 'prov_path': prov, 'description': 'الوصف\n' + 'إفصاح: الصوت مولّد.',
           'ai_disclosure': 'إفصاح: الصوت مولّد.', 'desc_gate': ok_gate, 'spoken_path': spoken}
    env.update(over)
    return env


def run_checks():
    ok = fail = 0

    def t(name, cond, d=''):
        nonlocal ok, fail
        if cond:
            ok += 1; print('  PASS  %s' % name)
        else:
            fail += 1; print('  FAIL  %s %s' % (name, d))

    d = tempfile.mkdtemp()

    # ١) البيئة السليمة
    UC.reset()
    try:
        UC.require_before_insert(_env(d))
        t('بيئة سليمة ⇒ العقد بيعدّى', UC.state()['passed'] is True)
    except SystemExit as e:
        t('بيئة سليمة ⇒ العقد بيعدّى', False, str(e)[:120])

    class FakeYT:
        class videos:
            @staticmethod
            def insert(**kw):
                return {'fake': True}

    try:
        r = UC.insert_request(FakeYT(), part='snippet')
        t('بعد العقد ⇒ insert_request بتشتغل', r == {'fake': True})
    except SystemExit as e:
        t('بعد العقد ⇒ insert_request بتشتغل', False, str(e)[:120])

    # ٣) اختبار العكس — الاستدعاء كله متشال
    UC.reset()
    try:
        UC.insert_request(FakeYT(), part='snippet')
        t('العقد ماتناداش ⇒ الرفع بيقف', False, 'عدّى!')
    except SystemExit as e:
        t('العقد ماتناداش ⇒ الرفع بيقف', 'UPLOAD_CONTRACT_NOT_CALLED' in str(e), str(e)[:100])

    # ٢) كل بوابة لوحدها
    cases = {
        'VOICE_PROVENANCE_MISSING': dict(wav_dir=os.path.join(d, 'nope_pkg')),
        'VOICE_ENGINE_GATE': None,          # provenance بمحرك غلط
        'VOICE_REF_MISMATCH': None,         # بصمة كليب غلط
        'AI_DISCLOSURE_MISSING': dict(ai_disclosure='سطر مش موجود'),
        'DESCRIPTION_CLAIMS_GATE_FAIL': None,   # بوابة بترجع ١
    }
    for gate, over in cases.items():
        dd = tempfile.mkdtemp()
        if gate == 'VOICE_ENGINE_GATE':
            env = _env(dd)
            json.dump({'schema': 'chatterbox_v1', 'voice_engine': 'edge',
                       'model': 'x', 'revision': 'r', 'reference_sha256': REF,
                       'exaggeration': 0.7, 'cfg_weight': 0.5},
                      open(env['prov_path'], 'w', encoding='utf-8'))
        elif gate == 'VOICE_REF_MISMATCH':
            env = _env(dd)
            json.dump({'schema': 'chatterbox_v1', 'voice_engine': 'chatterbox_cloned',
                       'model': 'x', 'revision': 'r', 'reference_sha256': 'deadbeef',
                       'exaggeration': 0.7, 'cfg_weight': 0.5},
                      open(env['prov_path'], 'w', encoding='utf-8'))
        elif gate == 'DESCRIPTION_CLAIMS_GATE_FAIL':
            bad = os.path.join(dd, 'gate_bad.py')
            open(bad, 'w', encoding='utf-8').write('import sys\nsys.exit(1)\n')
            env = _env(dd, desc_gate=bad)
        else:
            env = _env(dd, **over)
        UC.reset()
        try:
            UC.require_before_insert(env)
            t('%s مكسورة ⇒ الرفع بيقف' % gate, False, 'عدّى!')
        except SystemExit as e:
            t('%s مكسورة ⇒ الرفع بيقف' % gate, gate in str(e), str(e)[:100])
        t('%s ⇒ العقد مابيتعلّمش passed' % gate, UC.state()['passed'] is False)

    # ٤) الـuploader بينادى العقد قبل الـinsert
    src = open(UPLOADER, encoding='utf-8').read()
    tree = ast.parse(src)
    call_line = ins_line = None
    direct = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == 'require_before_insert':
                call_line = node.lineno
            if isinstance(f, ast.Attribute) and f.attr == 'insert_request':
                ins_line = node.lineno
            if isinstance(f, ast.Attribute) and f.attr == 'insert' \
                    and isinstance(f.value, ast.Call):
                direct.append(node.lineno)
    t('الـuploader بينادى require_before_insert', call_line is not None)
    t('الـuploader بيدخل من insert_request', ins_line is not None)
    t('العقد قبل الـinsert', (call_line or 10**6) < (ins_line or -1),
      'call=%s insert=%s' % (call_line, ins_line))
    t('مفيش videos().insert مباشرة', direct == [], str(direct))

    # ٥) **السكيما** (main، ٢١ ديسمبر ٢٠٢٦ ٣:٠٠ م): «مفتاح واحد بيتفحص = المفاتيح
    # التانية بتتكتب بأى حاجة». البيئة السليمة هى `chatterbox_v1`؛ واللى بعد كده بيبدّل
    # البروفينانس لوحده — عشان اللى بيتقاس هو السكيما مش حاجة تانية.
    def _prov_case(name, prov, want_err=None):
        dd = tempfile.mkdtemp()
        env = _env(dd)
        json.dump(prov, open(env['prov_path'], 'w', encoding='utf-8'))
        UC.reset()
        try:
            UC.require_before_insert(env)
            t(name, want_err is None,
              'عدّى والسكيما %r' % (UC.state().get('schema')))
            if want_err is None:
                t('%s ⇒ السكيما اتسجلت فى الحالة' % name, bool(UC.state().get('schema')))
        except SystemExit as e:
            t(name, want_err is not None and want_err in str(e), str(e)[:120])

    _prov_case('سكيما pkg_v1 كاملة ⇒ بتعدّى', {
        'schema': 'pkg_v1', 'voice_engine': 'chatterbox_cloned',
        'model_id': 'NAMAA-Space/NAMAA-Egyptian-TTS', 'checkpoint': 'ckpt-17',
        'reference_sha256': REF, 'reference_duration_s': 12.4})
    _prov_case('pkg_v1 ناقصة `checkpoint` ⇒ رفض',
               {'schema': 'pkg_v1', 'voice_engine': 'chatterbox_cloned',
                'model_id': 'm', 'reference_sha256': REF, 'reference_duration_s': 12.4},
               'VOICE_PROVENANCE_INCOMPLETE')
    _prov_case('سكيما مش معروفة ⇒ رفض',
               {'schema': 'whatever_v9', 'voice_engine': 'chatterbox_cloned',
                'model': 'm', 'revision': 'r', 'reference_sha256': REF,
                'exaggeration': 0.7, 'cfg_weight': 0.5},
               'VOICE_PROVENANCE_SCHEMA')
    _prov_case('حقل null ومذكور فى `unrecorded` ⇒ بيعدّى', {
        'schema': 'chatterbox_v1', 'voice_engine': 'chatterbox_cloned',
        'model': None, 'unrecorded': ['model'],
        'revision': 'bee585b6', 'reference_sha256': REF,
        'exaggeration': 0.7, 'cfg_weight': 0.5})
    _prov_case('حقل null ومش مذكور ⇒ رفض', {
        'schema': 'chatterbox_v1', 'voice_engine': 'chatterbox_cloned',
        'model': None, 'revision': 'bee585b6', 'reference_sha256': REF,
        'exaggeration': 0.7, 'cfg_weight': 0.5},
               'VOICE_PROVENANCE_INCOMPLETE')

    print('\nself-test: %d/%d' % (ok, ok + fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    if a.json:
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = run_checks()
        print(json.dumps({'rc': rc, 'log': buf.getvalue()}, ensure_ascii=False))
        return rc
    return run_checks()


if __name__ == '__main__':
    sys.exit(main())
