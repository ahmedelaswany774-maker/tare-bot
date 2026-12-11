# Publish spacing - ticket #161

## Solves
1. Teaser delay 15 min -> env `SHORT_TEASER_DELAY_MINUTES` (default 240).
2. 4-hour channel gap gate before any `publishAt`; a too-close slot is moved forward, never dropped.
3. One upload per minute per channel.

## Not solved - blocks merge
The throttle stamp is a runner-local file: it serialises uploads inside one job only. The five uploads in four seconds on 7 Dec came from separate runs. Merge needs a per-channel `concurrency:` group in the workflow plus the stamp committed back between runs (or a shared lock outside the runner). Without it the burst failure stays.

## Untested. First run must be DRY_RUN=1.

## publish_gate.py
```python
import json, os, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

GAP_H = float(os.environ.get("MIN_CHANNEL_GAP_HOURS", "4"))
INT_S = int(os.environ.get("MIN_UPLOAD_INTERVAL_SECONDS", "60"))
DIR = Path(os.environ.get("UPLOAD_THROTTLE_DIR", ".upload_throttle"))

def _iso(dt): return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
def _p(v): return datetime.fromisoformat(str(v).replace("Z", "+00:00")) if v else None

def verified_channel_id(yt):
    it = yt.channels().list(part="id", mine=True, maxResults=1).execute().get("items", [])
    if not it: raise RuntimeError("token has no channel")
    return it[0]["id"]

def channel_schedule(yt, cid, lookback=20):
    up = yt.channels().list(part="contentDetails", id=cid).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pub, sch, page, seen = [], [], None, 0
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50, pageToken=page).execute()
        ids = [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        if ids:
            for v in yt.videos().list(part="status", id=",".join(ids), maxResults=50).execute().get("items", []):
                st = v.get("status", {})
                if st.get("privacyStatus") == "public" and st.get("publishedAt"): pub.append(_p(st["publishedAt"]))
                if _p(st.get("publishAt")): sch.append(_p(st["publishAt"]))
        seen += len(ids); page = r.get("nextPageToken")
        if not page or seen >= lookback: break
    return (max(pub) if pub else None), sorted(sch)

def next_allowed_slot(yt, cid, wanted, gap_h=None, now=None):
    gap_h = GAP_H if gap_h is None else gap_h
    now = now or datetime.now(timezone.utc); gap = timedelta(hours=gap_h)
    last, booked = channel_schedule(yt, cid); slot = wanted
    if last and slot - last < gap: slot = last + gap
    moved = True
    while moved:
        moved = False
        for b in booked:
            if abs(slot - b) < gap: slot = b + gap; moved = True
    if slot < now: slot = now
    return slot, {"last": _iso(last) if last else None, "scheduled": [_iso(x) for x in booked], "moved": slot != wanted}

def throttle_upload(cid):
    DIR.mkdir(exist_ok=True); f = DIR / (cid + ".json"); last = None
    if f.exists():
        try: last = _p(json.loads(f.read_text())["last_upload_at"])
        except Exception: last = None
    if last:
        w = INT_S - (datetime.now(timezone.utc) - last).total_seconds()
        if w > 0:
            print("::notice::throttle wait %.0fs on %s" % (w, cid)); time.sleep(w)
    f.write_text(json.dumps({"channel_id": cid, "last_upload_at": _iso(datetime.now(timezone.utc))}))
```

## short_youtube_uploader.py
- line ~25: add `TEASER_DELAY_MINUTES = int(os.environ.get("SHORT_TEASER_DELAY_MINUTES", "240"))`
- import: `import publish_gate`
- replace `teaser_dt = dt + __import__("datetime").timedelta(minutes=15)` with `teaser_dt = dt + __import__("datetime").timedelta(minutes=TEASER_DELAY_MINUTES)` then `teaser_dt, gate = publish_gate.next_allowed_slot(youtube, publish_gate.verified_channel_id(youtube), teaser_dt)`
- before `videos().insert`: `publish_gate.throttle_upload(channel_id)`

## story_youtube_uploader.py
- import: `import publish_gate`
- replace the `PUBLISH_DELAY_MINUTES > 0` block: compute `_wanted`, then `_slot, _gate = publish_gate.next_allowed_slot(youtube, channel["id"], _wanted)` and use `_slot` for `scheduled_publish_at`
- before `videos().insert`: `publish_gate.throttle_upload(channel["id"])`
