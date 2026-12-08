"""Set privacy on videos this token owns. Dry run unless APPLY=yes.

Usage (env): YT_TOKEN_JSON, VIDEO_IDS (comma/newline), PRIVACY, APPLY=no|yes
Refuses any id the token does not own; prints a status table first.
Created 2026-12-08 after 32 published قصص واقعيه videos were found non-public.
"""

import json, os, re
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

raw = os.environ["YT_TOKEN_JSON"].strip()
try:
    info = json.loads(raw)
except json.JSONDecodeError:
    info = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])

creds = Credentials(
    token=info.get("access_token") or info.get("token"),
    refresh_token=info["refresh_token"],
    token_uri=info.get("token_uri", "https://oauth2.googleapis.com/token"),
    client_id=info["client_id"],
    client_secret=info["client_secret"],
    scopes=info.get("scope", "https://www.googleapis.com/auth/youtube").split(),
)
yt = build("youtube", "v3", credentials=creds)

ids = [x for x in re.split(r"[,\s]+", os.environ["VIDEO_IDS"].strip()) if x]
target = os.environ["PRIVACY"]
apply = os.environ["APPLY"].strip().lower() == "yes"

print(f"ids={len(ids)} target={target} apply={apply}")
if not ids:
    raise SystemExit("no ids given")

found, missing = {}, []
for i in range(0, len(ids), 50):
    resp = yt.videos().list(part="snippet,status", id=",".join(ids[i:i + 50])).execute()
    for v in resp.get("items", []):
        found[v["id"]] = v
missing = [v for v in ids if v not in found]

print(f"\n{'id':14} {'now':10} {'uploadStatus':14} title")
for vid, v in found.items():
    st = v["status"]
    print(f"{vid:14} {st['privacyStatus']:10} {st.get('uploadStatus',''):14} {v['snippet']['title'][:50]}")

if missing:
    print(f"\nNOT OWNED BY THIS TOKEN / NOT FOUND ({len(missing)}): {','.join(missing)}")
    raise SystemExit("refusing: some ids are not owned by this token. Nothing was changed.")

if not apply:
    print("\nDRY RUN. Nothing changed. Re-run with apply=yes to set the target privacy.")
    raise SystemExit(0)

print("\nApplying...")
for vid in ids:
    now = found[vid]["status"]["privacyStatus"]
    if now == target:
        print(f"  {vid} already {target}; skipped")
        continue
    yt.videos().update(part="status", body={
        "id": vid,
        "status": {"privacyStatus": target, "selfDeclaredMadeForKids": found[vid]["status"].get("selfDeclaredMadeForKids", False)},
    }).execute()
    print(f"  {vid} {now} -> {target} OK")
print("\nDone. Verify with a dry run.")
