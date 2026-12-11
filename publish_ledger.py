"""Shared publish ledger for tare-bot channels.

One file, `state/publish-ledger.json`, holds every channel's publish slots.
A writer reserves a slot by writing the file with the `sha` it read
(compare-and-swap): if another writer got there first the write fails with a
conflict, the writer re-reads, recomputes the slot, and either takes a later
slot or refuses. Reading the ledger before writing is not a lock; the failing
write is.

Design: https://github.com/ahmedelaswany774-maker/elaswany-hq-data/issues/177

States: reserved -> publishing -> published | released
        scheduled  (imported from a YouTube publishAt already on the channel)
        cancelled  (a scheduled slot that is no longer on YouTube)

Usage in an uploader:

    import publish_ledger
    ...
    lease = publish_ledger.reserve(wanted_at=short_scheduled)
    ... insert ...
    publish_ledger.finish(lease, video_id=short_id)

If the process dies between reserve() and finish(), the lease expires and is
released by the reaper, so a crash never blocks a slot forever.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

LEDGER_PATH = "state/publish-ledger.json"
DEFAULT_GAP_HOURS = 4.0
DEFAULT_LEASE_MINUTES = 20
MAX_SHIFT_MINUTES = 240
BLOCKING_STATES = ("published", "scheduled", "reserved", "publishing")


class Conflict(Exception):
    """The ledger changed between our read and our write (HTTP 409)."""


class Refused(Exception):
    """The slot would have to move further than allowed; nothing was written."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse(ts):
    if not ts:
        return None
    return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _master_record(master):
    """The master this upload came from: a path, or a dict with file/sha256/commit."""
    if master is None:
        return None
    if isinstance(master, dict):
        return dict(master)
    return {"ref": str(master)}


def _qa(result, detail=None, at=None):
    """A QA result: 'pass' / 'fail' / 'not_run', or a dict kept as given."""
    if result is None:
        return None
    if isinstance(result, dict):
        rec = dict(result)
        rec.setdefault("at", _iso(at or _now()))
        return rec
    return {"result": str(result), "at": _iso(at or _now()), "detail": detail}


def empty_ledger() -> dict:
    return {"version": 1, "updated_at": _iso(_now()), "channels": {}, "history": []}


class GitHubContentsStore:
    """CAS over the GitHub contents API. Needs GITHUB_TOKEN with contents:write."""

    def __init__(self, repo=None, path=LEDGER_PATH, token=None, api="https://api.github.com"):
        self.repo = repo or os.environ["GITHUB_REPOSITORY"]
        self.path = path
        self.token = token or os.environ["GITHUB_TOKEN"]
        self.api = api.rstrip("/")

    def _call(self, method, url, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Accept", "application/vnd.github+json")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code in (409, 422):
                raise Conflict(f"HTTP {e.code} {body[:200]}")
            if e.code == 404:
                return None
            raise

    def read(self):
        got = self._call("GET", f"{self.api}/repos/{self.repo}/contents/{self.path}?ref=main")
        if not got:
            return empty_ledger(), None
        raw = base64.b64decode(got["content"]).decode()
        return json.loads(raw), got["sha"]

    def write(self, ledger: dict, sha, message: str):
        payload = {
            "message": message,
            "content": base64.b64encode(
                (json.dumps(ledger, ensure_ascii=False, indent=2) + "\n").encode()
            ).decode(),
            "branch": "main",
        }
        if sha:
            payload["sha"] = sha
        got = self._call("PUT", f"{self.api}/repos/{self.repo}/contents/{self.path}", payload)
        return (got or {}).get("content", {}).get("sha")


class Lease:
    def __init__(self, store, channel, slot_at, lease_id, expires_at, ledger, sha):
        self.store = store
        self.channel = channel
        self.slot_at = slot_at
        self.lease_id = lease_id
        self.expires_at = expires_at
        self._sha = sha
        self._ledger = ledger
        self.state = "reserved"
        self._hooked = True

    def __repr__(self):
        return f"<Lease {self.channel} {self.slot_at} {self.lease_id}>"


_OPEN_LEASES = []


def _release_orphans():
    for lease in list(_OPEN_LEASES):
        try:
            release(lease, reason="process_exit_without_commit")
        except Exception as e:  # never mask the original failure
            print(f"[publish_ledger] could not release {lease.lease_id}: {e}", file=sys.stderr)


import atexit  # noqa: E402  (kept next to its only use)

atexit.register(_release_orphans)


def _channel(ledger: dict, key: str, gap_hours=None) -> dict:
    ch = ledger["channels"].setdefault(
        key, {"name": key, "min_gap_hours": DEFAULT_GAP_HOURS, "slots": []}
    )
    if gap_hours is not None:
        ch["min_gap_hours"] = float(gap_hours)
    ch.setdefault("min_gap_hours", DEFAULT_GAP_HOURS)
    ch.setdefault("slots", [])
    return ch


def last_occupied(ch: dict, now=None):
    """Latest slot that still holds its time.

    A reservation whose lease expired is a crashed run: its time is free again
    even if the reaper has not tidied the record yet, so a dead process can
    never hold a channel hostage.
    """
    now = now or _now()
    times = []
    for s in ch["slots"]:
        state = s.get("state")
        if state not in BLOCKING_STATES:
            continue
        if state in ("reserved", "publishing"):
            exp = _parse(s.get("expires_at"))
            if exp and exp < now:
                continue
        t = _parse(s.get("slot_at"))
        if t:
            times.append(t)
    return max(times) if times else None


def next_slot(ch: dict, now=None):
    now = now or _now()
    last = last_occupied(ch, now=now)
    if not last:
        return now
    candidate = last + timedelta(hours=float(ch["min_gap_hours"]))
    return max(candidate, now)


def reserve(wanted_at=None, channel=None, gap_hours=None, lease_minutes=DEFAULT_LEASE_MINUTES,
            store=None, max_attempts=3, max_shift_minutes=MAX_SHIFT_MINUTES, log=None,
            actor=None, master=None):
    """Reserve the earliest slot at or after `wanted_at`. Raises Refused / Conflict."""
    store = store or GitHubContentsStore()
    channel = channel or os.environ.get("PUBLISH_CHANNEL", "default")
    wanted = _parse(wanted_at) if wanted_at else None
    say = log or (lambda m: None)

    for attempt in range(1, max_attempts + 1):
        ledger, sha = store.read()
        ch = _channel(ledger, channel, gap_hours)
        earliest = next_slot(ch)
        slot = max(earliest, wanted) if wanted else earliest
        shift = (slot - wanted).total_seconds() / 60.0 if wanted else 0.0
        if shift > max_shift_minutes:
            raise Refused(
                f"{channel}: wanted {_iso(wanted)} but the earliest free slot is "
                f"{_iso(earliest)} (+{shift:.0f} min > {max_shift_minutes} min); nothing written"
            )
        lease_id = "L-" + uuid.uuid4().hex[:16].upper()
        expires = _now() + timedelta(minutes=lease_minutes)
        ch["slots"].append({
            "slot_at": _iso(slot), "state": "reserved", "video_id": None,
            "wanted_at": _iso(wanted) if wanted else _iso(_now()),
            "by": actor or os.environ.get("PUBLISH_ACTOR", "unknown"),
            "at": _iso(_now()), "lease_id": lease_id, "expires_at": _iso(expires),
            "reason": None, "master": _master_record(master), "qa": {},
        })
        ch["slots"].sort(key=lambda s: s.get("slot_at") or "")
        ledger["updated_at"] = _iso(_now())
        ledger.setdefault("history", []).append({
            "at": _iso(_now()), "channel": channel, "slot_at": _iso(slot),
            "from": None, "to": "reserved",
            "by": os.environ.get("PUBLISH_ACTOR", "unknown"), "lease_id": lease_id,
        })
        try:
            new_sha = store.write(ledger, sha, f"ledger: reserve {channel} {_iso(slot)} [{lease_id}]")
        except Conflict as e:
            say(f"  attempt {attempt}: 409 CONFLICT on {channel} {_iso(slot)} -> re-read")
            if attempt == max_attempts:
                raise
            continue
        say(f"  attempt {attempt}: reserved {channel} {_iso(slot)} lease={lease_id}")
        lease = Lease(store, channel, _iso(slot), lease_id, _iso(expires), ledger, new_sha)
        _OPEN_LEASES.append(lease)
        return lease
    raise Conflict("exhausted attempts")


def _set_state(lease: Lease, state: str, video_id=None, reason=None, attempts=4, log=None,
               extra=None):
    say = log or (lambda m: None)
    for attempt in range(1, attempts + 1):
        ledger, sha = lease.store.read()
        ch = _channel(ledger, lease.channel)
        hit = None
        for s in ch["slots"]:
            if s.get("lease_id") == lease.lease_id and s.get("state") in ("reserved", "publishing"):
                hit = s
                break
        if hit is None:
            raise Refused(f"lease {lease.lease_id} is no longer open (released or reaped)")
        hit["state"] = state
        hit["reason"] = reason
        if video_id:
            hit["video_id"] = video_id
        for key, value in (extra or {}).items():
            if value is not None:
                hit[key] = value
        if state in ("published", "released"):
            hit["lease_id_closed"] = hit.get("lease_id")
            hit["lease_id"] = None
            hit["expires_at"] = None
        ledger["updated_at"] = _iso(_now())
        ledger.setdefault("history", []).append({
            "at": _iso(_now()), "channel": lease.channel, "slot_at": hit["slot_at"],
            "from": "reserved", "to": state, "by": os.environ.get("PUBLISH_ACTOR", "unknown"),
            "lease_id": lease.lease_id, "reason": reason, "video_id": video_id,
        })
        try:
            lease.store.write(ledger, sha, f"ledger: {state} {lease.channel} {hit['slot_at']} [{lease.lease_id}]")
        except Conflict:
            say(f"  {state}: 409 on attempt {attempt}, re-read")
            continue
        lease.state = state
        if lease in _OPEN_LEASES:
            _OPEN_LEASES.remove(lease)
        say(f"  {state}: {lease.channel} {hit['slot_at']} video={video_id or '-'}")
        return True
    raise Conflict(f"could not mark {lease.lease_id} {state} after {attempts} attempts")


def finish(lease: Lease, video_id: str, qa_pixels=None, qa_gate=None, master=None, log=None):
    """The upload landed: the slot becomes published and holds its time forever.

    A published slot always carries `by`, `master` and both QA results. When a
    caller passes no QA result the slot says `not_recorded` instead of staying
    silent: an upload whose QA nobody recorded has to be visible as such.
    """
    extra = {}
    master_rec = _master_record(master)
    if master_rec is not None:
        extra["master"] = master_rec
    current = {}
    for slot in _channel(lease._ledger, lease.channel)["slots"]:
        if slot.get("lease_id") == lease.lease_id:
            current = slot
            break
    qa = dict(current.get("qa") or {})
    if qa_pixels is not None:
        qa["pixels"] = _qa(qa_pixels)
    if qa_gate is not None:
        qa["gate"] = _qa(qa_gate)
    qa.setdefault("pixels", {"result": "not_recorded", "at": _iso(_now())})
    qa.setdefault("gate", {"result": "not_recorded", "at": _iso(_now())})
    extra["qa"] = qa
    return _set_state(lease, "published", video_id=video_id, log=log, extra=extra)


def release(lease: Lease, reason="failed", log=None):
    """The upload failed: free the time so the next writer can use it."""
    return _set_state(lease, "released", reason=reason, log=log)


def find_video(video_id: str, store=None):
    """Who published this video, from which master, with what QA. None if absent."""
    ledger, _ = (store or GitHubContentsStore()).read()
    for key, ch in ledger.get("channels", {}).items():
        for slot in ch.get("slots", []):
            if slot.get("video_id") == video_id:
                rec = dict(slot)
                rec["channel"] = key
                return rec
    return None


def reap(store=None, now=None, log=None):
    """Release leases past their expiry. Run from a cron workflow."""
    store = store or GitHubContentsStore()
    now = now or _now()
    say = log or print
    freed = 0
    for attempt in range(1, 5):
        ledger, sha = store.read()
        expired = []
        for key, ch in ledger.get("channels", {}).items():
            for s in ch.get("slots", []):
                if s.get("state") in ("reserved", "publishing"):
                    exp = _parse(s.get("expires_at"))
                    if exp and exp < now:
                        expired.append((key, s))
        if not expired:
            say("reaper: nothing expired")
            return 0
        for key, s in expired:
            s["state"] = "released"
            s["reason"] = "lease_expired"
            ledger.setdefault("history", []).append({
                "at": _iso(now), "channel": key, "slot_at": s.get("slot_at"),
                "from": "reserved", "to": "released", "lease_id": s.get("lease_id"),
                "reason": "lease_expired",
            })
            s["lease_id_closed"] = s.get("lease_id")
            s["lease_id"] = None
            s["expires_at"] = None
        ledger["updated_at"] = _iso(now)
        try:
            store.write(ledger, sha, f"ledger: reap {len(expired)} expired lease(s)")
        except Conflict:
            say(f"reaper: 409 on attempt {attempt}, re-read")
            continue
        freed = len(expired)
        say(f"reaper: released {freed} expired lease(s)")
        return freed
    raise Conflict("reaper could not write after 4 attempts")


# --------------------------------------------------------------------------
# self-test: proves the refusal, not just the happy path
# --------------------------------------------------------------------------

class MemoryStore:
    """In-memory stand-in with the same CAS contract as the GitHub store.

    `barrier` makes concurrent readers see the same sha, which is exactly the
    race that a read-then-write reservation loses.
    """

    def __init__(self, ledger=None, barrier=None):
        self.data = ledger or empty_ledger()
        self.sha = "sha-0"
        self.n = 0
        self.barrier = barrier
        self._lock = __import__("threading").Lock()
        self._first_reads = 0

    def read(self):
        snapshot = (json.loads(json.dumps(self.data)), self.sha)
        if self.barrier is not None:
            # only the first two reads are held together: that is the race
            with self._lock:
                self._first_reads += 1
                first = self._first_reads <= 2
            if first:
                self.barrier.wait(timeout=5)
        return snapshot

    def write(self, ledger, sha, message):
        if sha != self.sha:
            raise Conflict(f"409 stale sha (got {sha}, head {self.sha})")
        self.n += 1
        self.data = json.loads(json.dumps(ledger))
        self.sha = f"sha-{self.n}"
        return self.sha


def _self_test():
    import threading

    ok = True

    print("== test 1: two writers race for the same slot")
    barrier = threading.Barrier(2)
    store = MemoryStore(barrier=barrier)
    results, errors = {}, {}

    def worker(name):
        try:
            results[name] = reserve(channel="quiz", store=store, log=lambda m, n=name: print(f"[{n}]{m}"))
        except Exception as e:
            errors[name] = e

    ts = [threading.Thread(target=worker, args=(n,)) for n in ("A", "B")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    slots = [(n, results[n].slot_at) for n in results]
    for n, s in sorted(slots):
        print(f"[{n}] RESULT reserved at {s}")
    for n, e in sorted(errors.items()):
        print(f"[{n}] RESULT error {type(e).__name__}: {e}")
    for n, lease in results.items():
        finish(lease, video_id=f"vid-{n}")
    print("[A/B] both read the same sha before writing; one write won")
    distinct = len({s for _, s in slots})
    if len(results) == 2 and distinct == 2:
        print("PASS: both reserved, at different slots (second one moved, never the same time)")
    elif len(results) == 1:
        print("PASS: only one reservation landed; the other was refused")
    else:
        print("FAIL: a slot was double-held")
        ok = False

    print()
    print("== test 2: one writer is refused when the slot would move too far")
    store2 = MemoryStore()
    first = reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store2,
                    max_shift_minutes=0, log=lambda m: print(f"[C]{m}"))
    print(f"[C] RESULT reserved at {first.slot_at}")
    try:
        reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store2,
                max_shift_minutes=0, log=lambda m: print(f"[D]{m}"))
        print("[D] RESULT reserved -> FAIL, the taken slot was handed out twice")
        ok = False
    except Refused as e:
        print(f"[D] RESULT Refused: {e}")
        print("PASS: taken slot refused, nothing written")

    print()
    print("== test 3: release frees the time, published does not")
    store3 = MemoryStore()
    a = reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store3)
    release(a, reason="upload_failed_500", log=lambda m: print(f"[E]{m}"))
    b = reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store3,
                max_shift_minutes=0, log=lambda m: print(f"[F]{m}"))
    print(f"[F] RESULT reused released time {b.slot_at}")
    finish(b, video_id="vid123", log=lambda m: print(f"[G]{m}"))
    try:
        reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store3, max_shift_minutes=0)
        print("FAIL: a published slot was handed out again")
        ok = False
    except Refused as e:
        print(f"[H] RESULT Refused: {e}")
        print("PASS: published slot holds its time")

    print()
    print("== test 4: the reaper frees an expired lease (crashed run)")
    store4 = MemoryStore()
    crashed = reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store4,
                      lease_minutes=20)
    _OPEN_LEASES.remove(crashed)  # simulate a process that died: no release on exit
    print(f"[I] lease {crashed.lease_id} expires {crashed.expires_at}")
    freed = reap(store=store4, now=_parse(crashed.expires_at) + timedelta(seconds=1),
                 log=lambda m: print(f"[I]{m}"))
    try:
        reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store4, max_shift_minutes=0)
        print(f"[J] RESULT freed={freed}, time reusable")
        print("PASS: expired lease released")
    except Refused as e:
        print(f"[J] RESULT Refused: {e} -> FAIL, the crash still blocks the slot")
        ok = False

    print()
    print("== test 5: an expired lease nobody reaped does not block the channel")
    store5 = MemoryStore()
    dead = reserve(wanted_at="2026-12-11T13:30:00Z", channel="quiz", store=store5, lease_minutes=20)
    _OPEN_LEASES.remove(dead)
    print(f"[K] crashed lease {dead.lease_id} expired {dead.expires_at}, reaper NOT run")
    after = _parse(dead.expires_at) + timedelta(minutes=1)
    ch = store5.data["channels"]["quiz"]
    lo = last_occupied(ch, now=after)
    print(f"[K] last occupied time now: {_iso(lo) if lo else 'none (its own slot is ignored)'}")
    try:
        nxt = next_slot(ch, now=after)
        print(f"[K] next free slot: {_iso(nxt)}")
        if nxt > after + timedelta(minutes=1):
            print("FAIL: the dead lease still pushed the next slot forward")
            ok = False
        else:
            print("PASS: the dead lease does not hold the channel")
    except Exception as e:
        print(f"[K] FAIL: {e}")
        ok = False

    print()
    print("== test 6: every published slot says who / from which master / with what QA")
    store6 = MemoryStore()
    os.environ["PUBLISH_ACTOR"] = "ES-046"
    lease6 = reserve(wanted_at="2026-12-11T13:30:00Z", channel="stories", store=store6,
                     master={"file": "bebo-episode-master.mp4", "sha256": "07db1120", "commit": "035289b"})
    finish(lease6, video_id="PkL63h6wOTQ", qa_pixels="pass", qa_gate="fail")
    rec = find_video("PkL63h6wOTQ", store=store6)
    print("[L] " + json.dumps({k: rec.get(k) for k in ("channel", "slot_at", "state", "by", "video_id", "master", "qa")}, ensure_ascii=False))
    if not (rec.get("by") == "ES-046" and rec.get("master", {}).get("commit") == "035289b"
            and rec["qa"]["pixels"]["result"] == "pass" and rec["qa"]["gate"]["result"] == "fail"
            and rec["qa"]["pixels"].get("at")):
        print("FAIL: the slot does not carry who/master/qa")
        ok = False
    else:
        print("PASS: who, master and both QA results are on the slot, each with a time")

    print()
    print("== test 7: a published slot with no QA recorded says so")
    store7 = MemoryStore()
    lease7 = reserve(wanted_at="2026-12-11T13:30:00Z", channel="stories", store=store7)
    finish(lease7, video_id="noqa123")
    rec7 = find_video("noqa123", store=store7)
    print("[M] qa=" + json.dumps(rec7.get("qa"), ensure_ascii=False) + " by=" + str(rec7.get("by")))
    if rec7["qa"]["pixels"]["result"] == "not_recorded" and rec7["qa"]["gate"]["result"] == "not_recorded":
        print("PASS: silence is recorded as not_recorded, not hidden")
    else:
        print("FAIL: missing QA was hidden")
        ok = False

    print()
    print("SELF-TEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv):
    if "--self-test" in argv:
        return _self_test()
    if "--reap" in argv:
        reap(log=print)
        return 0
    if "--who" in argv:
        video_id = argv[argv.index("--who") + 1]
        rec = find_video(video_id)
        print(json.dumps(rec, ensure_ascii=False, indent=2) if rec
              else f"{video_id}: not in the ledger")
        return 0 if rec else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
