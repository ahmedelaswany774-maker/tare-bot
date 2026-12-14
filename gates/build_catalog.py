#!/usr/bin/env python3
"""build_catalog.py — rebuild dup_catalog.json from the API before a render.

A catalogue is a snapshot, not a source. A gate that checks against the day it
was built is a history lesson: a title uploaded yesterday comes back "free".

This pulls the channel's uploads live and writes the catalogue in the shape
topic_check.py already reads. It only reads from YouTube.

  python3 build_catalog.py --out gates/dup_catalog.json

Credentials come from the environment the render job already has:
  YT_TOKEN_JSON, YT_CLIENT_ID, YT_CLIENT_SECRET

Exit 0 = catalogue rebuilt
Exit 2 = it could not be rebuilt — the caller must treat that as "the check did
         not run" and stop. A stale catalogue is worse than none: it answers with
         confidence about a world that has moved on.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = 'https://www.googleapis.com/youtube/v3'


def die(msg):
    print(json.dumps({'verdict': 'error', 'advice': msg}, ensure_ascii=False))
    sys.exit(2)


def token():
    raw = os.getenv('YT_TOKEN_JSON')
    cid = os.getenv('YT_CLIENT_ID')
    csec = os.getenv('YT_CLIENT_SECRET')
    if raw:
        try:
            data = json.loads(raw)
        except Exception:
            die('YT_TOKEN_JSON is not valid JSON')
        cid = data.get('client_id') or cid
        csec = data.get('client_secret') or csec
        rt = data.get('refresh_token')
    else:
        rt = os.getenv('YT_REFRESH_TOKEN')
    if not (cid and csec and rt):
        die('no YouTube credentials in the environment (YT_TOKEN_JSON or YT_CLIENT_ID/SECRET/REFRESH)')
    body = urllib.parse.urlencode({'client_id': cid, 'client_secret': csec,
                                   'refresh_token': rt, 'grant_type': 'refresh_token'}).encode()
    try:
        r = urllib.request.urlopen('https://oauth2.googleapis.com/token', data=body, timeout=30)
        return json.load(r)['access_token']
    except Exception as exc:
        die('token refresh failed: %s' % exc)


def api(path, params, at):
    url = API + '/' + path + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + at})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as exc:
        die('%s failed: HTTP %s %s' % (path, exc.code, exc.read()[:200].decode('utf8', 'replace')))
    except Exception as exc:
        die('%s failed: %s' % (path, exc))



# 2026-12-14 (ES-029): دالة `rss_entries` و`merge_rss` اتشالوا من هنا.
# فيد الـRSS بيرجّع بيانات بايتة (آخر نشر ٢٨ نوفمبر لكل الأربع قنوات بينما القنوات
# نشرت ١٣ ديسمبر)، فدمجه فى كاتالوج التكرار كان بيخلى فيديو اتنشر امبارح يبان «متاح».
# الكاتالوج بيتبنى من الـYouTube Data API بس (`channels` → `playlistItems` → `videos`).
CHANNELS = [
    ('قصص واقعيه', 'UCfqsWjDgOICGKo3WJnzn16Q'),
    ('الملف ٧١', 'UCjq7jtUdNOGSVWmflzZ-DNg'),
    ('تقني', 'UCn_cJbdVN5L9KDKT8_MxZ8A'),
    ('حكايات جدو', 'UCkaHbGTrjmtCrmoyQaz2z5A'),
    ('اختبر نفسك', 'UCFF3wt0qEKouJmeE84Av9kw'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='gates/dup_catalog.json')
    ap.add_argument('--max-pages', type=int, default=12)
    a = ap.parse_args()

    at = token()
    ch = api('channels', {'part': 'snippet,contentDetails', 'mine': 'true'}, at).get('items') or []
    if not ch:
        die('this token is not tied to a channel')
    ch = ch[0]
    channel_id = ch['id']
    channel_name = ch['snippet']['title']
    uploads = ch['contentDetails']['relatedPlaylists']['uploads']

    ids, page = [], ''
    for _ in range(a.max_pages):
        p = {'part': 'snippet', 'playlistId': uploads, 'maxResults': 50}
        if page:
            p['pageToken'] = page
        d = api('playlistItems', p, at)
        for it in d.get('items', []):
            ids.append(it['snippet']['resourceId']['videoId'])
        page = d.get('nextPageToken', '')
        if not page:
            break
    if not ids:
        die('the uploads playlist came back empty — refusing to write an empty catalogue')

    videos = []
    for i in range(0, len(ids), 50):
        d = api('videos', {'part': 'snippet,status,contentDetails', 'id': ','.join(ids[i:i + 50])}, at)
        for it in d.get('items', []):
            videos.append({
                'channel': channel_name,
                'channel_id': channel_id,
                'video_id': it['id'],
                'title': it['snippet']['title'],
                'duration': it['contentDetails'].get('duration'),
                'privacy': it['status'].get('privacyStatus'),
                'publishedAt': it['snippet'].get('publishedAt'),
            })

    out = {
        'built_at': time.time(),
        'built_at_human': time.strftime('%Y-%m-%d %H:%M %Z'),
        'source': 'live YouTube Data API pull at render time',
        'channels': sorted({v['channel'] for v in videos}),
        'count': len(videos),
        'videos': videos,
    }
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({'verdict': 'built', 'channel': channel_name, 'videos': len(videos),
                      'out': a.out}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
