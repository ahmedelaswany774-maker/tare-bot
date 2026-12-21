#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_uploads_api.py — آخر رفعات القنوات من YouTube Data API (مش من الـRSS).

ليه: فيد الـRSS بيرجّع بيانات بايتة. قاسها تامر ١٤ ديسمبر ٢٠٢٦ ٠٥:٣٩ ص:
`feeds/videos.xml` رجّع آخر نشر ٢٨ نوفمبر لكل الأربع قنوات، بينما القنوات نشرت
١٣ ديسمبر (صفحة الفيديو نفسها `Published: 2026-12-13`). أى رقم مبنى على الفيد
بايت، والليدجر المبنى عليه بيكدب.

المصدر: `channels.list` (ياخد uploads playlist) ثم `playlistItems.list`
(`contentDetails.videoPublishedAt` = تاريخ نشر مطلق، مش نسبى).

الخرج: مجلد فيه ملف JSON لكل قناة، بنفس الشكل اللى `ops/gateway/rss_ledger.py`
فى ريبو elaswany-hq-data بيقراه:
  {"channel": "<الاسم>", "entries": [{"id": "yt:video:<id>", "published": "<ISO>", "title": "..."}]}

بوابة طزاجة: لو أحدث `published` أقدم من ٣ أيام، السكربت بيرجع ٣ ومبيكتبش أى ملف.
الكاتب بيستعمل exit code مختلف عن الفشل العادى، عشان الـworkflow يفرّق بين
«الجلب فشل» و«الجلب نجح بس البيانات بايتة».

الاستخدام:
  YT_TOKEN_JSON='{...}' python3 gates/fetch_uploads_api.py --out /tmp/rss
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://www.googleapis.com/youtube/v3"

CHANNELS = {
    "UCjq7jtUdNOGSVWmflzZ-DNg": "الملف 71",
    "UCkaHbGTrjmtCrmoyQaz2z5A": "حكايات جدو",
    "UCfqsWjDgOICGKo3WJnzn16Q": "قصص واقعيه",
    "UCn_cJbdVN5L9KDKT8_MxZ8A": "تقني",
    "UCFF3wt0qEKouJmeE84Av9kw": "اختبر نفسك",
}

MAX_AGE = timedelta(days=3)
# مفيش سقف للعدد: الليدجر وظيفته العدّ، وحد بيقصّ العدّ بيلغى الوظيفة.
# الدالة بتمشى على كل الصفحات؛ الرقم الكبير إشارة تتحذّر، مش سبب يتقصّ.
PER_CHANNEL_WARN = 500

EXIT_FETCH_FAILED = 2
EXIT_STALE = 3


def fail(msg, code=EXIT_FETCH_FAILED):
    print(json.dumps({"verdict": "error", "reason": msg}, ensure_ascii=False))
    sys.exit(code)


def access_token():
    raw = os.getenv("YT_TOKEN_JSON")
    cid = os.getenv("YT_CLIENT_ID")
    csec = os.getenv("YT_CLIENT_SECRET")
    rt = os.getenv("YT_REFRESH_TOKEN")
    if raw:
        try:
            data = json.loads(raw)
        except Exception:
            fail("YT_TOKEN_JSON is not valid JSON")
        cid = data.get("client_id") or cid
        csec = data.get("client_secret") or csec
        rt = data.get("refresh_token") or rt
    if not (cid and csec and rt):
        fail("no YouTube credentials in the environment (YT_TOKEN_JSON or YT_CLIENT_ID/SECRET/REFRESH_TOKEN)")
    body = urllib.parse.urlencode({
        "client_id": cid,
        "client_secret": csec,
        "refresh_token": rt,
        "grant_type": "refresh_token",
    }).encode()
    try:
        with urllib.request.urlopen("https://oauth2.googleapis.com/token", data=body, timeout=30) as r:
            return json.load(r)["access_token"]
    except Exception as exc:
        fail("token refresh failed: %s" % exc)


def api(path, params, token):
    url = API + "/" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        fail("%s failed: HTTP %s %s" % (path, exc.code, exc.read()[:200].decode("utf8", "replace")))
    except Exception as exc:
        fail("%s failed: %s" % (path, exc))


def uploads_playlist(channel_id, token):
    d = api("channels", {"part": "contentDetails", "id": channel_id}, token)
    items = d.get("items") or []
    if not items:
        fail("channels.list returned nothing for %s (token may not own this channel)" % channel_id)
    return items[0]["contentDetails"]["relatedPlaylists"]["uploads"]


def entries_for(channel_id, token):
    pl = uploads_playlist(channel_id, token)
    out = []
    page = None
    while True:
        params = {"part": "snippet,contentDetails", "playlistId": pl, "maxResults": 50}
        if page:
            params["pageToken"] = page
        d = api("playlistItems", params, token)
        for it in d.get("items") or []:
            vid = (it.get("contentDetails") or {}).get("videoId") or (it.get("snippet") or {}).get("resourceId", {}).get("videoId")
            pub = (it.get("contentDetails") or {}).get("videoPublishedAt")
            title = (it.get("snippet") or {}).get("title") or ""
            if vid and pub:
                out.append({"id": "yt:video:" + vid, "published": pub, "title": title})
        page = d.get("nextPageToken")
        if not page:
            break
    out.sort(key=lambda e: e["published"], reverse=True)
    if len(out) > PER_CHANNEL_WARN:
        print("تحذير: %s رجّع %d رفعة — الملف بيكبر، وده إشارة مش سبب نقصّ."
              % (channel_id, len(out)), file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/rss")
    ap.add_argument("--max-age-days", type=int, default=3)
    a = ap.parse_args()

    token = access_token()
    data = {}
    for cid, name in CHANNELS.items():
        data[cid] = {"channel": name, "entries": entries_for(cid, token)}
        print("%s: %d entries" % (name, len(data[cid]["entries"])), file=sys.stderr)

    newest = None
    for cid, d in data.items():
        for e in d["entries"]:
            try:
                dt = datetime.fromisoformat(e["published"].replace("Z", "+00:00"))
            except Exception:
                continue
            if newest is None or dt > newest:
                newest = dt

    if newest is None:
        fail("no entries came back from any channel", EXIT_STALE)

    age = datetime.now(timezone.utc) - newest
    print(json.dumps({
        "newest_entry": newest.isoformat(),
        "age_hours": round(age.total_seconds() / 3600, 1),
        "entries": sum(len(d["entries"]) for d in data.values()),
    }, ensure_ascii=False))

    if age > timedelta(days=a.max_age_days):
        fail("stale: newest upload is %.1f hours old (> %d days) — nothing written" % (age.total_seconds() / 3600, a.max_age_days), EXIT_STALE)

    os.makedirs(a.out, exist_ok=True)
    for cid, d in data.items():
        with open(os.path.join(a.out, cid + ".json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    print(json.dumps({"out": a.out, "channels": len(data)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
