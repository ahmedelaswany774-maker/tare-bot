#!/usr/bin/env python3
"""topic_check.py — is this topic already on one of our channels?

STANDALONE: python3 standard library only. No tokens, no network, no other
file from this repo. It reads one JSON catalogue (dup_catalog.json) and
answers. That is the point: every agent can run it on its own sandbox.

  python3 topic_check.py "العنوان المقترح"
  python3 topic_check.py "العنوان المقترح" --catalog /path/dup_catalog.json

Exit 0  = free       (no video carries this title or this topic)
Exit 12 = duplicate  (do not write the script)
Exit 2  = the check itself failed — never treat it as free
"""
import json
import os
import re
import sys
import unicodedata

# question words and glue: they make two videos on the same topic look different
STOP = set("""ازاي إزاي مين علي على من في فى عن مع ال الي إلى اللى اللي ده دي دا هو هي كام
حاجه حاجة حاجات ليه لماذا اعرف اعمل خليك خلى عندك بتاع بتاعتك كل لحد قبل بعد دلوقتي
النهاردة ثانية دقيقة دقايق انا انت احنا مش ولا لكن كده زي برضه تاني تانى""".split())

DROP = re.compile(r'[|#].*$')          # channel tag and hashtags
TOPIC_MIN_SHARED = 2                   # real words in common
TOPIC_SHARED_STRONG = 3                # this many, or
TOPIC_SCORE_STRONG = 0.80              # this share of the smaller keyword set


def normalise(title):
    t = DROP.sub('', title or '')
    t = re.sub(r'[^\w\s]', ' ', t)
    t = unicodedata.normalize('NFKC', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def keywords(title):
    t = DROP.sub('', title or '')
    t = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', t)          # diacritics, tatweel
    t = unicodedata.normalize('NFKC', t)
    t = t.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا').replace('ى', 'ي').replace('ة', 'ه')
    t = re.sub(r'[^\w\s]', ' ', t)
    return {w for w in t.split() if len(w) > 2 and w not in STOP}


def topic_score(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def is_topic_hit(qk, title):
    shared = qk & keywords(title)
    if len(shared) < TOPIC_MIN_SHARED:
        return None
    sc = topic_score(qk, keywords(title))
    if len(shared) >= TOPIC_SHARED_STRONG or sc >= TOPIC_SCORE_STRONG:
        return {'score': round(sc, 3), 'shared': sorted(shared)}
    return None


def check(title, catalog):
    key = normalise(title)
    qk = keywords(title)
    if not key:
        return {'verdict': 'error', 'advice': 'empty title — there is nothing to check'}
    if not qk:
        return {'verdict': 'error',
                'advice': 'no content words in the title to compare (question words only)'}
    exact, topic = [], []
    for v in catalog.get('videos', []):
        t = v.get('title', '')
        if normalise(t) == key:
            exact.append(dict(v, kind='exact'))
            continue
        hit = is_topic_hit(qk, t)
        if hit:
            topic.append(dict(v, kind='topic', **hit))
    topic.sort(key=lambda h: -h['score'])
    if not exact and not topic:
        advice = ('free: none of the %d videos in the catalogue carries this title or this topic'
                  % len(catalog.get('videos', [])))
        verdict = 'free'
    else:
        bits = []
        for h in exact[:3]:
            bits.append('same title: %s on %s (%s)' % (h.get('video_id'), h.get('channel'), h.get('privacy')))
        for h in topic[:3]:
            bits.append('same topic %.2f: %s on %s (%s) — %s'
                        % (h['score'], h.get('video_id'), h.get('channel'), h.get('privacy'), h.get('title')))
        advice = 'duplicate: ' + ' | '.join(bits)
        verdict = 'duplicate'
    return {'verdict': verdict, 'title': title, 'keywords': sorted(qk),
            'catalog_built_at': catalog.get('built_at_human'), 'advice': advice,
            'blocking': exact + topic}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    catalog_path = None
    for i, a in enumerate(sys.argv):
        if a == '--catalog' and i + 1 < len(sys.argv):
            catalog_path = sys.argv[i + 1]
            args = [x for x in args if x != catalog_path]
    if not args:
        print(json.dumps({'verdict': 'error', 'advice': 'pass a proposed title'}, ensure_ascii=False))
        return 2
    catalog_path = catalog_path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                'dup_catalog.json')
    if not os.path.exists(catalog_path):
        print(json.dumps({'verdict': 'error',
                          'advice': 'catalogue not found: %s — the check did not run' % catalog_path},
                         ensure_ascii=False))
        return 2
    try:
        catalog = json.load(open(catalog_path, encoding='utf-8'))
        r = check(args[0], catalog)
    except Exception as exc:
        print(json.dumps({'verdict': 'error', 'advice': 'the check failed: %s' % str(exc)[:200]},
                         ensure_ascii=False))
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if r['verdict'] == 'free':
        return 0
    if r['verdict'] == 'duplicate':
        return 12
    return 2          # error: the check did not run — never 12, never 0


if __name__ == '__main__':
    sys.exit(main())
