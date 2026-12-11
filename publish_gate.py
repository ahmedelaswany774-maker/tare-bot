"""Publish spacing rules for every YouTube uploader in this repo.

Parent order, 11 Dec 2026 (ticket #161):
  1. No more than one upload per minute on the same channel.
  2. No two publishes closer than MIN_CHANNEL_GAP_HOURS (default 4h) on the same channel.
  3. A publish time that is too close is moved forward to the next allowed slot, never dropped.

Every uploader must call:
    channel_id = verified_channel_id(youtube)
    publish_gate.throttle_upload(channel_id)          # before videos().insert
    when, gate = publish_gate.next_allowed_slot(youtube, channel_id, wanted)
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

MIN_CHANNEL_GAP_HOURS = float(os.environ.get("MIN_CHANNEL_GAP_HOURS", "4"))
MIN_UPLOAD_INTERVAL_SECONDS = int(os.environ.get("MIN_UPLOAD_INTERVAL_SECONDS", "60"))
THROTTLE_DIR = Path(os.environ.get("UPLOAD_THROTTLE_DIR", ".upload_throttle"))


def _iso(dt):
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(value):
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def verified_channel_id(yt):
    """The channel the token actually owns — never the account, never a name."""
    items = yt.channels().list(part="id", mine=True, maxResults=1).execute().get("items", [])
    if not items:
        raise RuntimeError("OAuth token has no accessible YouTube channel.")
    return items[0]["id"]


def channel_schedule(yt, channel_id, lookback=20):
    """(latest published time, every scheduled publish time) on ONE channel."""
    uploads = (
        yt.channels().list(part="contentDetails", id=channel_id).execute()["items"][0]
        ["contentDetails"]["relatedPlaylists"]["uploads"]
    )
    published, scheduled, page, seen = [], [], None, 0
    while True:
        resp = yt.playlistItems().list(
            part="contentDetails", playlistId=uploads, maxResults=50, pageToken=page
        ).execute()
        ids = [i["contentDetails"]["videoId"] for i in resp.get("items", [])]
        if ids:
            vids = yt.videos().list(part="status", id=",".join(ids), maxResults=50).execute()
            for v in vids.get("items", []):
                st = v.get("status", {})
                if st.get("privacyStatus") == "public" and st.get("publishedAt"):
                    published.append(_parse(st["publishedAt"]))
                when = _parse(st.get("publishAt"))
                if when:
                    scheduled.append(when)
        seen += len(ids)
        page = resp.get("nextPageToken")
        if not page or seen >= lookback:
            break
    return (max(published) if published else None), sorted(scheduled)


def next_allowed_slot(yt, channel_id, requested, min_gap_hours=None, now=None):
    """Move a wanted publish time to the first slot that respects the channel gap."""
    min_gap_hours = MIN_CHANNEL_GAP_HOURS if min_gap_hours is None else min_gap_hours
    now = now or datetime.now(timezone.utc)
    gap = timedelta(hours=min_gap_hours)
    last_published, scheduled = channel_schedule(yt, channel_id)
    slot = requested
    if last_published and slot - last_published < gap:
        slot = last_published + gap
    changed = True
    while changed:
        changed = False
        for booked in scheduled:
            if abs(slot - booked) < gap:
                slot = booked + gap
                changed = True
    if slot < now:
        slot = now
    return slot, {
        "channel_id": channel_id,
        "last_published": _iso(last_published) if last_published else None,
        "scheduled": [_iso(s) for s in scheduled],
        "requested": _iso(requested),
        "moved": slot != requested,
        "gap_hours": min_gap_hours,
    }


def throttle_upload(channel_id):
    """Block until this channel has not uploaded for MIN_UPLOAD_INTERVAL_SECONDS.

    The stamp lives on disk, so it serialises uploads inside one job. Across
    separate workflow runs the file has to be committed back (or the workflow
    needs a per-channel concurrency group) or the minute rule cannot be seen.
    """
    THROTTLE_DIR.mkdir(exist_ok=True)
    stamp = THROTTLE_DIR / "{}.json".format(channel_id)
    last = None
    if stamp.exists():
        try:
            last = _parse(json.loads(stamp.read_text(encoding="utf-8"))["last_upload_at"])
        except Exception:
            last = None
    if last:
        wait = MIN_UPLOAD_INTERVAL_SECONDS - (datetime.now(timezone.utc) - last).total_seconds()
        if wait > 0:
            print("::notice::Upload throttle: waiting {:.0f}s on {}".format(wait, channel_id))
            time.sleep(wait)
    stamp.write_text(
        json.dumps({"channel_id": channel_id, "last_upload_at": _iso(datetime.now(timezone.utc))}),
        encoding="utf-8",
    )
