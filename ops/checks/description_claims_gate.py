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
# **فاصل الآلاف العربى `٬` (U+066C) مش فاصل عشرى** (main، ٢٠ ديسمبر ٩:٣٤ ص):
# «١٠٬١٦٠ متر» كانت بتتقسم لـ`10` و`160` ⇒ مخالفات وهمية + أرقام حقيقية بتختفى.
# الفاصلة العشرية العربية `٫` (U+066B). الاتنين لازم يتقروا صح.
_THOUSANDS = '\u066c,'          # ٬ و ,
_DECIMAL = '\u066b.'            # ٫ و .
NUM_RE = re.compile(
    r'[0-9\u0660-\u0669]+'
    r'(?:[' + _THOUSANDS + r'][0-9\u0660-\u0669]{3})*'
    r'(?:[' + _DECIMAL + r'][0-9\u0660-\u0669]+)?')


def num_value(raw):
    """الرقم كقيمة موحّدة: فواصل الآلاف بتتشال، والعشرية بتتحول لنقطة."""
    s = str(raw).translate(AR_DIGITS)
    for ch in _THOUSANDS:
        s = s.replace(ch, '')
    for ch in _DECIMAL:
        s = s.replace(ch, '.')
    return s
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


# ===== (أ) الرقم المنطوق بالكلمة = الرقم المكتوب (main، ٢٠ ديسمبر ٩:٣٥ ص) =====
# «تلاتين طن» فى الصوت = «٣٠» فى الوصف. من غير كده البوابة بتصيح على النضيف.
# التطبيع بيحوّل ة→ه وى→ي، فالمفاتيح مكتوبة بعد التطبيع.
_NW_RAW = {
    'واحد': 1, 'واحده': 1, 'اتنين': 2, 'اثنين': 2, 'اثنتين': 2,
    'تلاته': 3, 'ثلاثه': 3, 'تلات': 3, 'ثلاث': 3, 'تلاتا': 3,
    'اربعه': 4, 'اربع': 4, 'خمسه': 5, 'خمس': 5, 'سته': 6, 'ست': 6,
    'سبعه': 7, 'سبع': 7, 'تمانيه': 8, 'ثمانيه': 8, 'تسعه': 9, 'تسع': 9,
    'عشره': 10, 'عشر': 10,
    'حداشر': 11, 'احداشر': 11, 'اتناشر': 12, 'اثناشر': 12, 'تلتاشر': 13,
    'تلاتاشر': 13, 'اربعتاشر': 14, 'خمستاشر': 15, 'ستاشر': 16,
    'سبعتاشر': 17, 'تمنتاشر': 18, 'تسعتاشر': 19,
    'عشرين': 20, 'تلاتين': 30, 'ثلاثين': 30, 'اربعين': 40, 'خمسين': 50,
    'ستين': 60, 'سبعين': 70, 'تمنين': 80, 'تمانين': 80, 'ثمانين': 80, 'تسعين': 90,
    'ميه': 100, 'مايه': 100, 'مئه': 100, 'ميتين': 200, 'متين': 200,
    'تلتميه': 300, 'ثلاثميه': 300, 'اربعميه': 400, 'خمسميه': 500,
    'ستميه': 600, 'سبعميه': 700, 'تمنميه': 800, 'تسعميه': 900,
}
_NW = {}
for _k, _v in _NW_RAW.items():
    _NW[norm(_k)] = _v
_MAG_ADD = {'الفين': 2000, 'مليونين': 2000000}
_MAG_MUL = {'الف': 1000, 'الاف': 1000, 'تلاف': 1000, 'مليون': 1000000, 'مليار': 1000000000}
_MAG_ADD = {norm(k): v for k, v in _MAG_ADD.items()}
_MAG_MUL = {norm(k): v for k, v in _MAG_MUL.items()}


def _fmt(v):
    return str(int(v)) if abs(v - int(v)) < 1e-9 else ('%g' % v)


def spoken_numbers(text):
    """الأرقام اللى اتقالت بالكلمة فى نص الفيديو: «تلاتين» ⇒ 30، «ألفين» ⇒ 2000،
    «عشرين ألف» ⇒ 20000، «مية وعشرين» ⇒ 120. بتتضاف لأرقام الأرقام مش بتستبدلها."""
    vals, total, cur, innum = set(), 0, 0, False

    def flush():
        nonlocal total, cur, innum
        if innum:
            v = total + cur
            if v:
                vals.add(_fmt(v))
        total, cur, innum = 0, 0, False

    for t in norm(text).split():
        base = t
        if t.startswith('و') and len(t) > 2 and (t[1:] in _NW or t[1:] in _MAG_ADD or t[1:] in _MAG_MUL):
            base = t[1:]
        if base in _NW:
            cur += _NW[base]; innum = True
        elif base in _MAG_ADD:
            total += _MAG_ADD[base]; innum = True
        elif base in _MAG_MUL:
            total += (cur or 1) * _MAG_MUL[base]; cur = 0; innum = True
        else:
            flush()
    flush()
    return vals


# ===== (ب) سطور المصدر والإفصاح تخرج من المقابلة =====
# أسماء المواقع وتواريخ المصادر دليل مش ادعاء عن الفيديو (main، ٢٠ ديسمبر ٩:٣٥ ص).
CITATION_MARKERS = [
    'المصدر', 'المصادر', 'مصدر:', 'إفصاح', 'افصاح', 'الإفصاح',
    'الصوت مولّد', 'الصوت مولد', 'القصة والصوت', 'القصه والصوت',
    'الكروت والرسوم', 'الحلقة الكاملة', 'الحلقه الكامله',
    'شاهد الحلقة', 'شاهد الحلقه',
    # **تسميات تنقّل مش ادعاءات** (main، ٩:٥٦ ص: «التنظيم والميتاداتا مش ادعاءات»).
    # «اسمع الحلقة كاملة من Playlist:» كانت بتسيب كلمة Playlist كاسم لاتينى مخالف.
    'اسمع الحلقة كاملة', 'اسمع الحلقه كامله', 'Playlist',
]


# **ترقيم السلسلة مش ادعاء محتوى** (main، ٢٠ ديسمبر ٩:٥٦ ص):
# «البوابة تقارن ادعاءات المحتوى. التنظيم والميتاداتا والروابط مش ادعاءات.»
# «البارت 8 و9 من ٩» كان بيطلع مخالفتين على كل حلقة نضيفة.
SERIES_RE = re.compile(
    r'(?:البارت|البارتات|بارت|الجزء|جزء|الحلقة|الحلقه|حلقة|part|episode|ep)\s*'
    r'[0-9\u0660-\u0669]+'
    r'(?:\s*(?:و|,|،|-|–|/)\s*[0-9\u0660-\u0669]+)*'
    r'(?:\s*من\s*[0-9\u0660-\u0669]+)?'
    # **«رقم 17» اسم مش كمية:** «تسجيلات الغرفة رقم 17» هو عنوان السلسلة.
    r'|رقم\s*[0-9\u0660-\u0669]+', re.I)


def strip_citations(text):
    out = []
    for ln in re.split(r'\n|<br\s*/?>', str(text or '')):
        # **أى سطر فيه لينك بيتشال بالكامل** مش اللينك بس (main، ٩:٥٦ ص) —
        # سطر «Playlist: https://…» كان بيسيب كلمة Playlist كادعاء.
        if URL_RE.search(ln):
            out.append('')
            continue
        ln = SERIES_RE.sub(' ', ln)
        cut = len(ln)
        for m in CITATION_MARKERS:
            i = ln.find(m)
            if i != -1:
                cut = min(cut, i)
        h = ln.find('#')
        if h != -1:
            cut = min(cut, h)
        out.append(ln[:cut])
    return '\n'.join(out)


URL_RE = re.compile(r'(https?://\S+|www\.\S+|\S+@\S+)')


def strip_links(text):
    """**اللينك مش ادعاء منطوق** — بيتشال قبل استخراج الأسماء والأرقام.
    (الرابط بيحمل اسم القناة/الدومين لاتينى، ومش المفروض يتقابل بالكلام اللى فى الفيديو.)"""
    return URL_RE.sub(' ', str(text or ''))


def claims(description):
    # **الترتيب مهم:** السطر بيتشال بلينكه قبل ما اللينك يتشال — وإلا الكلمة بتفضل.
    description = strip_links(strip_citations(description))
    nums = sorted({num_value(n) for n in NUM_RE.findall(description)})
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
    vnums = {num_value(n) for n in NUM_RE.findall(video_text)} | spoken_numbers(video_text)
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
        srt_plain2 = "1\n00:00:01,000 --> 00:00:03,000\nالحفرة عادية\n"
        cases = [
            # **فاصل الآلاف مش فاصل عشرى** (main، ٢٠ ديسمبر ٩:٣٤ ص): «١٠٬١٦٠» رقم واحد.
            # من غير الحالتين دول، كل رقم فوق الألف بيتقسم لمخالفتين وهميتين.
            ('١٠٬١٦٠ رقم واحد', 'طاحت من ١٠٬١٦٠ متر', 'البعثة طاحت من ١٠٬١٦٠ متر', 0),
            ('١٠٬١٦٠ مش 10 و160', 'طاحت من ١٠٬١٦٠ متر', 'طاحت من ١٠ متر و١٦٠', 1),
            ('١٠٫٥ فاصلة عشرية', 'المسافة ١٠٫٥ كيلو', 'المسافة ١٠٫٥ كيلو', 0),
            ('١٠٫٥ مش ١٠ و٥', 'المسافة ١٠٫٥ كيلو', 'المسافة ١٠ كيلو و٥', 1),
            ('ادعاء مش فى الفيديو', 'البعثة لقيتهم بالأقمار الصناعية وقرن', srt_plain, 1),
            ('وصف مطابق', 'البعثة وصلت المقبرة', srt_plain, 0),
            ('الادعاء موجود فى الفيديو', 'البعثة شافت الأقمار الصناعية والقرن', srt_rich, 0),
            ('رقم مش منطوق', 'الفيديو بيقول 20', srt_plain, 1),
            # (أ) الرقم بالكلمة = الرقم المكتوب
            ('تلاتين = ٣٠', 'التابوت ٣٠ طن', 'التابوت تلاتين طن', 0),
            ('ألفين = ٢٠٠٠', 'الناس بتمشى فوقه من ٢٠٠٠ سنة', 'الناس بتمشى فوقه من ألفين سنة', 0),
            ('مية وعشرين = ١٢٠', 'الحفرة ١٢٠ متر', 'الحفرة مية وعشرين متر', 0),
            ('عشرين ألف = ٢٠٠٠٠', 'الحفرة ٢٠٠٠٠ متر', 'الحفرة عشرين ألف متر', 0),
            ('٤٠ مش تلاتين', 'التابوت ٤٠ طن', 'التابوت تلاتين طن', 1),
            # (ب) المصدر والإفصاح مش ادعاءات
            ('سطر المصدر مش ادعاء', 'الحفرة عادية\nالمصدر: BBC News ١٩ يوليو ٢٠١٨', srt_plain2, 0),
            ('سطر الإفصاح مش ادعاء', 'الحفرة عادية\nإفصاح: الصوت مولّد بالذكاء الاصطناعي', srt_plain2, 0),
            ('الهاشتاج مش ادعاء', 'الحفرة عادية\n#قصص_واقعية #قصص_حقيقية', srt_plain2, 0),
            ('والمصدر مبيخبّيش الرقم الحقيقى', 'التابوت ٤٠ طن\nالمصدر: BBC News', srt_plain2, 1),
            # (ج) اللينك والميتاداتا مش ادعاءات (main، ٩:٥٦ ص)
            ('سطر فيه لينك بيتشال كله', 'الحفرة عادية\nPlaylist: https://youtube.com/playlist?list=X', srt_plain2, 0),
            ('ترقيم السلسلة مش ادعاء', 'البارت 8 و9 من ٩.\nالحفرة عادية', srt_plain2, 0),
            ('ترقيم السلسلة بالعربى', 'الجزء ٣ من ٩\nالحفرة عادية', srt_plain2, 0),
            ('والرقم فى المحتوى لسه بيتقاس', 'الحفرة ٤٠ متر\nالبارت 8 من ٩', srt_plain2, 1),
            ('تسمية Playlist مش ادعاء', 'الحفرة عادية\nاسمع الحلقة كاملة من Playlist: السلسلة', srt_plain2, 0),
            ('«رقم 17» اسم مش كمية', 'مقطع من «تسجيلات الغرفة رقم 17»\nالحفرة عادية', srt_plain2, 0),
            ('والرقم العادى لسه بيتقاس', 'الحفرة ٤٠ متر\nمقطع من «تسجيلات الغرفة رقم 17»', srt_plain2, 1),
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
