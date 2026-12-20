#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""description_claims_gate.py — الوصف يتقابل بالفيديو، مش بالمصدر.

**main، ٢٠ ديسمبر ٢٠٢٦ ٨:٥٧ ص:** «الوصف يوصف الفيديو المنشور. أى رقم أو ادعاء مش منطوق أو
مش ظاهر فى الفيديو — ميتحطش فى الوصف، حتى لو صح فى المصدر.» و«قبل النشر، قابل كل جملة فى
الوصف بالفيديو. الجملة اللى مش ليها أصل فى الفيديو تتشال.»

**مصدر نص الفيديو: ملف الكابشن `state/captions/<video>.srt`** — الكابشن المحروق نفسه،
**نص الفيديو بالحرف**. مفيش whisper، مفيش ترانسكريبت، مفيش تخمين.

**إيه اللى بيتقابل:** الأرقام · الأسماء اللاتينية · كلمات الادعاء (أقمار · بعثة · قرن …).
**مش الجملة كلها** — الوصف بيعيد الصياغة، فالتطابق الحرفى هيفشل دايمًا.

**مفيش SRT ⇒ `complete: false` و exit ٣ — «مفيش بيانات» ≠ «مفيش مخالفة».**

    python3 ops/checks/description_claims_gate.py --description-file d.txt --srt state/captions/abc.srt
    python3 ops/checks/description_claims_gate.py --text "..." --srt-path ... --json
"""
import argparse, json, os, re, sys

AR_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')
DIACRITICS = re.compile(r'[\u0617-\u061A\u064B-\u0652\u0670\u0640]')
NUM_RE = re.compile(r'[0-9\u0660-\u0669]+(?:[.,][0-9\u0660-\u0669]+)?')
LATIN_NAME_RE = re.compile(r'\b[A-Z][A-Za-z]{2,}\b')

# كلمات الادعاء: لو ظهرت فى الوصف لازم يكون ليها أصل فى الفيديو.
CLAIM_WORDS = [
    'أقمار', 'اقمار', 'صناعية', 'بعثة', 'بعثه', 'قرن', 'مجلة', 'مجله', 'دراسة', 'دراسه',
    'جامعة', 'جامعه', 'حكومة', 'حكومه', 'وزارة', 'وزاره', 'شركة', 'شركه', 'منظمة', 'منظمه',
    'جائزة', 'جائزه', 'مليون', 'مليار', 'ألف', 'الف', 'نسبة', 'نسبه', 'أول', 'اول',
]

# كلمات وظيفية مش ادعاءات — استبعادها بيمنع ضجيج لا نهائى.
STOP = set("""
من في على إلى الى عن مع هذا هذه ذلك تلك التي الذي التى اللى كان كانت يكون تكون
كل بعض غير بين بعد قبل حتى لكن أو او ثم قد لقد ما لا لم لن هو هي هم أنا أنت انا انت
هو وهي كانوا كذلك أيضا ايضا جدا جداً حيث كما عندما إذا اذا لأن لان لكى لكي وهو وهى
فى فيه فيها منه منها عليه عليها إليه اليها به بها له لها بها و أو ثم بل إن ان
""".split())


def norm(s):
    s = str(s or '').translate(AR_DIGITS)
    s = DIACRITICS.sub('', s)
    s = re.sub(r'[أإآٱ]', 'ا', s)
    s = s.replace('ى', 'ي').replace('ة', 'ه').replace('ؤ', 'و').replace('ئ', 'ي')
    s = re.sub(r'[^\w\s]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip().lower()


def stem(tok):
    t = tok
    # حروف الجر والربط الملتصقة: بالأقمار ⇒ ب + ال + أقمار
    if len(t) > 5 and t[0] in 'وبلكف':
        t = t[1:]
    if t.startswith('ال') and len(t) > 4:
        t = t[2:]
    for suf in ('ه', 'ات', 'ين', 'ون'):
        if t.endswith(suf) and len(t) > 4:
            t = t[:-len(suf)]
            break
    return t


def srt_text(path):
    raw = open(path, encoding='utf-8', errors='replace').read()
    lines = []
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln or ln.isdigit() or '-->' in ln:
            continue
        lines.append(ln)
    return ' '.join(lines)


def claims(description):
    nums = sorted({n.replace(',', '').translate(AR_DIGITS) for n in NUM_RE.findall(description)})
    latin = sorted(set(LATIN_NAME_RE.findall(description)))
    dnorm = norm(description)
    toks = {stem(t) for t in dnorm.split()}
    seen, present = set(), []
    for w in CLAIM_WORDS:
        nw = norm(w)
        if stem(nw) in toks and nw not in seen:
            seen.add(nw)
            present.append(w)
    content = [w for w in dnorm.split() if len(w) >= 3 and w not in STOP and not w.isdigit()]
    return nums, latin, present, content


def check(description, video_text):
    nums, latin, claim_words, content = claims(description)
    vnorm = norm(video_text)
    vnums = {n.replace(',', '') for n in NUM_RE.findall(video_text.translate(AR_DIGITS))}
    missing = {
        'numbers': [n for n in nums if n not in vnums],
        'names': [w for w in latin if w.lower() not in vnorm],
        'claims': [w for w in claim_words if stem(norm(w)) not in {stem(t) for t in vnorm.split()}],
        'words': [w for w in content if w not in vnorm],
    }
    blocking = missing['numbers'] + missing['names'] + missing['claims']
    return {'ok': not blocking, 'blocking': blocking, 'missing': missing,
            'checked': {'numbers': len(nums), 'names': len(latin), 'claims': len(claim_words),
                        'content_words': len(content)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', default=None, help='نص الوصف مباشرةً')
    ap.add_argument('--description-file', default=None)
    ap.add_argument('--srt', default=None, help='ملف الكابشن بتاع نفس الفيديو')
    ap.add_argument('--strict-words', action='store_true',
                    help='يفشل كمان على أى كلمة محتوى مش موجودة (افتراضى: تقرير بس)')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--self-test', action='store_true', help='الأربع حالات على بيانات مصنوعة')
    a = ap.parse_args()

    if a.self_test:
        srt_plain = "1\n00:00:01,000 --> 00:00:03,000\nالبعثة وصلت المقبرة\n"
        srt_rich = "1\n00:00:01,000 --> 00:00:03,000\nالبعثة شافت الأقمار الصناعية والقرن\n"
        cases = [
            ('ادعاء مش فى الفيديو', 'البعثة لقيتهم بالأقمار الصناعية وقرن', srt_plain, 1),
            ('وصف مطابق', 'البعثة وصلت المقبرة', srt_plain, 0),
            ('الادعاء موجود فى الفيديو', 'البعثة شافت الأقمار الصناعية والقرن', srt_rich, 0),
            ('رقم مش منطوق', 'الفيديو بيقول 20', srt_plain, 1),
        ]
        bad = 0
        for name, desc, srt, want in cases:
            path = '/tmp/dcg_selftest.srt'
            open(path, 'w', encoding='utf-8').write(srt)
            rc = 0 if check(desc, srt_text(path))['ok'] else 1
            got = 'PASS' if rc == 0 else 'FAIL'
            ok = rc == want
            bad += 0 if ok else 1
            print('%-28s -> %s (متوقع %s) %s' % (name, got, 'PASS' if want == 0 else 'FAIL', '✓' if ok else '✗'))
        print('SELF-TEST:', 'PASS' if not bad else 'FAIL (%d)' % bad)
        return 0 if not bad else 1

    if a.text:
        desc = a.text
    elif a.description_file:
        desc = open(a.description_file, encoding='utf-8').read()
    else:
        print(json.dumps({'state': 'unmeasured', 'why': 'مفيش وصف (--text أو --description-file)'}, ensure_ascii=False))
        return 3

    if not a.srt or not os.path.exists(a.srt):
        out = {'state': 'unmeasured', 'complete': False,
               'why': 'مفيش SRT للفيديو (%s) — «مفيش بيانات» مش «مفيش مخالفة»' % (a.srt or 'بلا مسار')}
        print(json.dumps(out, ensure_ascii=False, indent=1 if not a.json else None))
        return 3

    res = check(desc, srt_text(a.srt))
    ok = res['ok'] and (not a.strict_words or not res['missing']['words'])
    out = {'state': 'ok' if ok else 'fail', 'complete': True, 'srt': a.srt,
           'blocking': res['blocking'] + (res['missing']['words'] if a.strict_words else []),
           'missing': res['missing'], 'checked': res['checked'],
           'rule': 'الرقم أو الاسم أو الادعاء اللى مش فى الكابشن المحروق = مش فى الفيديو ⇒ يتشال من الوصف'}
    print(json.dumps(out, ensure_ascii=False, indent=1 if not a.json else None))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
