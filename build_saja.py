import os, re, json, subprocess, hashlib, requests, unicodedata
KEY = os.environ["PEXELS_API_KEY"]
PC = "src/audiobook/episode_dry/saja_ep1v2"
GAPS = {4,6,15,18,22,24,27,32,33,34,41}
def _dur(f): return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",f]))
durs = [_dur(f"{PC}/p{i:02d}.mp3") for i in range(43)]
os.makedirs("w", exist_ok=True)
subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","0.45","w/gap.wav"],check=True)
subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","1.0","w/tail.wav"],check=True)
lst = []
for i in range(43):
    af = []
    if i == 18: af.append("volume=2.8dB")
    if i == 42: af.append(f"afade=t=out:st={max(0,durs[i]-1.5):.2f}:d=1.5")
    cmd = ["ffmpeg","-y","-v","error","-i",f"{PC}/p{i:02d}.mp3","-ar","44100","-ac","1"]
    if af: cmd += ["-af", ",".join(af)]
    cmd.append(f"w/p{i:02d}.wav"); subprocess.run(cmd, check=True)
    if i in GAPS: lst.append("w/gap.wav")
    lst.append(f"w/p{i:02d}.wav")
lst.append("w/tail.wav")
open("w/list.txt","w").write("".join(f"file '{os.path.abspath(x)}'\n" for x in lst))
AUDIO = "saja_audio.mp3"
subprocess.run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i","w/list.txt","-codec:a","libmp3lame","-b:a","64k",AUDIO],check=True)
TOTAL = _dur(AUDIO)
print("audio total", TOTAL, flush=True)
Q = ["old house palm trees river dusk","young man mechanic garage working","hands bandage oil workshop closeup","woman standing doorway silhouette home",
"men sitting tea gathering traditional","night street city lights walking","men talking sitting room arab","old photograph hands",
"car driving city window rain","woman thinking window curtains","traditional house courtyard","woman cooking kitchen morning tea",
"woman sewing machine hands","old library dusty books","old family photographs frame","woman sitting alone window night",
"elderly men traditional clothing coffee","women sitting room talking","busy market street day","worried man hand on head",
"woman walking dark warehouse night","old documents papers desk","two people arguing shadow","jewelry ring red stone box",
"car arriving night headlights","crowd of men gathering night","men standing courtyard evening","man hand on shoulder sunset",
"warehouse boxes night","doctor bandaging hand","men sitting circle meeting traditional","man walking field sunset",
"old wooden door closing","burning papers fire","woman bed night lamp","old rusty metal box",
"construction workers foundation concrete","man reading letter desk","night window hand envelope","envelope on table hands",
"handwritten old letter closeup","guard lantern door night","phone ringing night"]
pieces = json.load(open("saja_pieces.json", encoding="utf-8"))
assert len(Q) == len(pieces) == len(durs)
starts, t = [], 0.0
for i, x in enumerate(durs):
    if i in GAPS: t += 0.45
    starts.append(t); t += x
ends = starts[1:] + [TOTAL]
os.makedirs("clips", exist_ok=True); os.makedirs("segs", exist_ok=True)
used, lic = set(), []
H = {"Authorization": KEY}
def search(q):
    for qq in (q, "cinematic night city", "dark street night"):
        r = requests.get("https://api.pexels.com/videos/search", headers=H,
            params={"query": qq, "orientation": "landscape", "per_page": 15, "size": "medium"}, timeout=40)
        if r.ok and r.json().get("videos"): return r.json()["videos"]
    return []
def pick(videos):
    for v in videos:
        if v["id"] in used or v.get("duration", 0) < 5: continue
        fs = [f for f in v["video_files"] if f.get("width") and f.get("file_type") == "video/mp4"]
        if not fs: continue
        ok = sorted([f for f in fs if 1280 <= f["width"] <= 1920], key=lambda f: f["width"])
        f = ok[0] if ok else sorted(fs, key=lambda f: -f["width"])[0]
        return v, f
    return None, None
def run(a): subprocess.run(a, check=True)
segs = []
for i, q in enumerate(Q):
    dur = ends[i] - starts[i]
    vids = search(q)
    got = []
    for _ in range(2):
        v, f = pick(vids)
        if not v: break
        used.add(v["id"])
        fn = f"clips/c{i:02d}_{len(got)}.mp4"
        open(fn, "wb").write(requests.get(f["link"], timeout=120).content)
        got.append(fn)
        lic.append({"piece": i, "query": q, "pexels_id": v["id"], "page": v["url"], "by": v["user"]["name"],
                    "by_url": v["user"]["url"], "license": "Pexels License (free commercial use, no attribution required)"})
    if not got:
        raise SystemExit(f"no clip for piece {i}")
    part = dur / len(got)
    for j, fn in enumerate(got):
        seg = f"segs/s{i:02d}_{j}.mp4"
        run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", fn, "-t", f"{part:.3f}",
             "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=25,eq=brightness=-0.05:saturation=0.9,setsar=1",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p", seg])
        segs.append(seg)
    print("piece", i, "ok", got, flush=True)
json.dump(lic, open("licenses.json", "w"), ensure_ascii=False, indent=1)
open("concat.txt", "w").write("".join(f"file '{s}'\n" for s in segs))
# subtitles
def strip(s):
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.replace("\u0640", "")
def ts(x):
    h = int(x // 3600); m = int(x % 3600 // 60); s = x % 60
    return f"{h}:{m:02d}:{s:05.2f}"
ev = []
for i, p in enumerate(pieces):
    words = strip(p).split()
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= 6 or re.search(r"[.؟!]$", w) and len(cur) >= 3:
            chunks.append(" ".join(cur)); cur = []
    if cur: chunks.append(" ".join(cur))
    tot = sum(len(c) for c in chunks); a = starts[i]; span = durs[i]
    for c in chunks:
        b = a + span * len(c) / tot
        ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Default,,0,0,0,,{c}")
        a = b
hook = "ورقة تنازل عن أرض… وتوقيع أبوها مزوّر"
head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Naskh Arabic,42,&H00FFFFFF,&H000000FF,&H00101010,&H78000000,-1,0,0,0,100,100,0,0,1,3,1,2,80,80,48,1
Style: Hook,Noto Kufi Arabic,54,&H0000E0FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,8,80,80,70,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ev.insert(0, f"Dialogue: 1,{ts(0)},{ts(5)},Hook,,0,0,0,,{{\\fad(200,400)}}{hook}")
open("subs.ass", "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")
run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-i", AUDIO,
     "-vf", "ass=subs.ass:fontsdir=/usr/share/fonts/truetype/noto", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "1", "-shortest", "-movflags", "+faststart", "saja_video.mp4"])
os.makedirs("review", exist_ok=True)
run(["ffmpeg", "-y", "-loglevel", "error", "-i", "saja_video.mp4", "-t", "15", "-c", "copy", "review/first15.mp4"])
for k, i in enumerate([0, 4, 12, 20, 33, 38]):
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{starts[i]+8:.1f}", "-i", "saja_video.mp4", "-frames:v", "1", f"review/frame_{k}_p{i}.jpg"])
# thumbnail: frame of piece 20 + 2 words
from PIL import Image, ImageDraw, ImageFont
import arabic_reshaper
from bidi.algorithm import get_display
run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{starts[20]+10:.1f}", "-i", "saja_video.mp4", "-frames:v", "1", "thumb_base.jpg"])
im = Image.open("thumb_base.jpg").convert("RGB").resize((1280, 720))
ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); dr = ImageDraw.Draw(ov)
dr.rectangle([0, 380, 1280, 720], fill=(0, 0, 0, 140))
im = Image.alpha_composite(im.convert("RGBA"), ov); dr = ImageDraw.Draw(im)
fnt = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoKufiArabic-Bold.ttf", 130)
txt = get_display(arabic_reshaper.reshape("التوقيع مزوّر"))
w = dr.textlength(txt, font=fnt)
dr.text(((1280 - w) / 2, 470), txt, font=fnt, fill=(255, 224, 0), stroke_width=8, stroke_fill=(0, 0, 0))
im.convert("RGB").save("saja_thumb.jpg", quality=90)
print("DONE")
