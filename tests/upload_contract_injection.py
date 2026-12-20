#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""upload_contract_injection — اختبار حقن على **مسار الرفع** نفسه.

**main، ٢٠ ديسمبر ١٠:٣١ ص:** «اختبار حقن لمسار الرفع: يشيل بوابة إلزامية من مسار الرفع،
ويثبت إن الرفع بيقف. وبعدين يرجّعها ويتأكد إنه بيمشى. ولو الاختبار عدّى والبوابة متشالة،
الاختبار بيقيس حاجة تانية.»

**اللى موجود فى `story_youtube_uploader.py`:** بوابات مكتوبة **سطر بسطر** فوق
`youtube.videos().insert(...)` — مفيش `do_insert` ولا `run_gates` ولا دالة بتتنادى.
يعنى **اللى بيمنع الرفع هو الترتيب فى الملف**، مش استدعاء. وده اللى الاختبار ده بيقيسه:
**البوابة موجودة فعلاً قبل `insert` على نفس المسار.**

**الحقن:** بنشيل بوابة واحدة من نسخة من الملف، **ونعيد نفس التحليل** — لازم يقول إنها
ناقصة. لو قال موجودة، يبقى التحليل بيقيس حاجة تانية والاختبار فاشل.

    python3 tests/upload_contract_injection.py
    python3 tests/upload_contract_injection.py --inject AI_DISCLOSURE_MISSING
    python3 tests/upload_contract_injection.py --json

exit 0 = كل البوابات الإلزامية على المسار · 9 = واحدة ناقصة · 2 = مش قادر أقرا المسار
"""
import argparse, ast, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
UPLOADER = os.path.join(os.path.dirname(HERE), 'story_youtube_uploader.py')

# **البوابات الإلزامية** — لو واحدة مش على مسار الرفع، الرفع بيبقى بلا حماية.
MANDATORY = [
    'VOICE_PROVENANCE_MISSING',
    'VOICE_ENGINE_GATE',
    'VOICE_REF_MISMATCH',
    'AI_DISCLOSURE_MISSING',
    'DESCRIPTION_CLAIMS_GATE_FAIL',
]

TOKEN = re.compile(r'^([A-Z][A-Z0-9_]{4,})')


def _insert_line(tree):
    """سطر `youtube.videos().insert(...)` — آخر نقطة قبل الرفع الفعلى."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'insert':
            return node.lineno
    return None


def guards(src):
    """البوابات: (اسم, سطر) لكل `raise SystemExit("<TOKEN>: …")` قبل `insert`."""
    tree = ast.parse(src)
    cut = _insert_line(tree)
    if cut is None:
        return None, None
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or node.lineno >= cut:
            continue
        exc = node.exc
        if not (isinstance(exc, ast.Call) and getattr(exc.func, 'id', '') == 'SystemExit'):
            continue
        if not exc.args:
            continue
        arg = exc.args[0]
        # **الرسالة ممكن تكون Constant، أو f-string، أو `"..." % (...)`** — التلاتة بيتقروا.
        if isinstance(arg, ast.BinOp) and isinstance(arg.left, ast.Constant) \
                and isinstance(arg.left.value, str):
            arg = arg.left
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            m = TOKEN.match(arg.value)
            if m:
                out.append((m.group(1), node.lineno))
        elif isinstance(arg, ast.JoinedStr):          # f-string
            for v in arg.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    m = TOKEN.match(v.value)
                    if m:
                        out.append((m.group(1), node.lineno))
                    break
    return sorted(out, key=lambda x: x[1]), cut


def analyse(src):
    g, cut = guards(src)
    if g is None:
        return {'state': 'not_run', 'why': 'مفيش `videos().insert` — مش مسار رفع'}, 2
    names = {n for n, _ in g}
    missing = [m for m in MANDATORY if m not in names]
    return {'state': 'fail' if missing else 'ok', 'insert_line': cut,
            'guards': [{'gate': n, 'line': l} for n, l in g],
            'missing': missing,
            'rule': 'البوابة الإلزامية لازم تكون قبل insert على نفس المسار — مش فى ملف تانى ولا بعد الرفع'}, \
        (9 if missing else 0)


def inject(src, gate):
    """شيل بوابة واحدة من النص — الحقن الحقيقى."""
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src)
    targets = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise):
            seg = ast.get_source_segment(src, node) or ''
            if gate in seg:
                targets.append((node.lineno, node.end_lineno))
    if not targets:
        return None
    # **`pass` مش حذف:** الـ`raise` ساعات بيكون الجملة الوحيدة جوه `if`، وحذفه بيكسر
    # الإزاحة والنص مايتقراش. الحقن الصح: نفس المكان، نفس الإزاحة، `pass`.
    out = list(lines)
    for start, end in targets:
        first = lines[start - 1]
        indent = first[:len(first) - len(first.lstrip())]
        out[start - 1] = indent + 'pass\n'
        for i in range(start, end):
            out[i] = ''
    return ''.join(out)


def self_test():
    ok = fail = 0

    def t(name, cond, d=''):
        nonlocal ok, fail
        if cond:
            ok += 1; print('  PASS  %s' % name)
        else:
            fail += 1; print('  FAIL  %s %s' % (name, d))

    if not os.path.exists(UPLOADER):
        print('  FAIL  مفيش مسار رفع: %s' % UPLOADER); return 1
    src = open(UPLOADER, encoding='utf-8').read()

    res, rc = analyse(src)
    t('كل البوابات الإلزامية على مسار الرفع', rc == 0, json.dumps(res.get('missing'), ensure_ascii=False))
    t('التحليل لقى سطر insert', res.get('insert_line') is not None, str(res.get('insert_line')))
    t('كل بوابة إلزامية ظهرت بالاسم',
      all(any(g['gate'] == m for g in res.get('guards', [])) for m in MANDATORY),
      str([g['gate'] for g in res.get('guards', [])]))

    # **المعايرة: كل بوابة لوحدها — نشيلها والتحليل لازم يقول ناقصة**
    for gate in MANDATORY:
        mutated = inject(src, gate)
        if mutated is None:
            t('حقن %s: البوابة اتشالت من النص' % gate, False, 'مش لاقيها')
            continue
        m2 = analyse(mutated)[0]
        gone = gate in (m2.get('missing') or [])
        t('حقن %s ⇒ التحليل بيقول ناقصة' % gate, gone, json.dumps(m2.get('missing'), ensure_ascii=False))
        # ولو التحليل عدّى والبوابة متشالة، الاختبار بيقيس حاجة تانية
        t('حقن %s ⇒ الرفع مبقاش محمى' % gate, m2['state'] == 'fail', m2['state'])

    # **والرجوع**: النص الأصلى لازم يعدّى تانى
    t('بعد الرجوع ⇒ عدّى', analyse(src)[1] == 0)

    print('\nself-test: %d/%d' % (ok, ok + fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--uploader', default=UPLOADER)
    ap.add_argument('--inject', default=None, help='اسم بوابة تشيلها وترجع التحليل')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not os.path.exists(a.uploader):
        print(json.dumps({'state': 'not_run', 'why': 'مفيش مسار رفع: %s' % a.uploader}, ensure_ascii=False))
        return 2
    src = open(a.uploader, encoding='utf-8').read()
    if a.inject:
        mutated = inject(src, a.inject)
        if mutated is None:
            print(json.dumps({'state': 'not_run', 'why': 'البوابة %r مش موجودة أصلاً' % a.inject},
                             ensure_ascii=False))
            return 2
        res, rc = analyse(mutated)
        res['injected'] = a.inject
        res['written'] = None
    else:
        res, rc = analyse(src)
    print(json.dumps(res, ensure_ascii=False, indent=None if a.json else 1))
    return rc


if __name__ == '__main__':
    sys.exit(main())
