import os, json, base64, sys
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
raw = os.environ["YT_TOKEN_JSON"].lstrip("\ufeff").strip()
if raw.lower().startswith("base64:"):
    raw = base64.b64decode(raw.split(":", 1)[1].strip()).decode()
info = json.loads(raw)
creds = Credentials.from_authorized_user_info(info)
yt = build("youtube", "v3", credentials=creds)
title = "ملّاحة الأهوار | الجزء الأول | رواية عراقية مسموعة من الجبايش"
desc = open("ahwar_desc.txt", encoding="utf-8").read().strip()
tags = ["رواية عراقية مسموعة", "قصة عراقية", "حكايات عراقية", "الأهوار", "الجبايش", "رواية صوتية", "قصص خيالية"]
body = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "24",
                    "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": True}}
req = yt.videos().insert(part="snippet,status", body=body,
                         media_body=MediaFileUpload(os.environ.get("VIDEO","ahwar_video.mp4"), chunksize=8 * 1024 * 1024, resumable=True))
resp = None
while resp is None:
    st, resp = req.next_chunk()
    if st:
        print("progress", int(st.progress() * 100))
vid = resp["id"]
print("VIDEO_ID", vid)
print("URL https://www.youtube.com/watch?v=" + vid)
ch = yt.channels().list(part="snippet", mine=True).execute()
print("CHANNEL", ch["items"][0]["id"], ch["items"][0]["snippet"]["title"])
try:
    yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(os.environ.get("THUMB","ahwar_thumb.jpg"))).execute()
    print("thumbnail set")
except Exception as e:
    print("thumbnail failed", type(e).__name__)
