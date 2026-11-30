import os, re, json, subprocess, hashlib, requests, unicodedata
KEY = os.environ["PEXELS_API_KEY"]
PC = "src/audiobook/episode_dry/ahwar_p1v6"
GAPS = {3,4,8,13,16,18,22,24,29,35,36,38,43,47,50,54,55,57}
def _dur(f): return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",f]))
durs = [_dur(f"{PC}/p{i:02d}.mp3") for i in range(59)]
os.makedirs("w", exist_ok=True)
subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","0.45","w/gap.wav"],check=True)
subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","1.0","w/tail.wav"],check=True)
lst = []
for i in range(59):
    af = []
    pass
    if i == 58: af.append(f"afade=t=out:st={max(0,durs[i]-1.5):.2f}:d=1.5")
    cmd = ["ffmpeg","-y","-v","error","-i",f"{PC}/p{i:02d}.mp3","-ar","44100","-ac","1"]
    if af: cmd += ["-af", ",".join(af)]
    cmd.append(f"w/p{i:02d}.wav"); subprocess.run(cmd, check=True)
    if i in GAPS: lst.append("w/gap.wav")
    lst.append(f"w/p{i:02d}.wav")
lst.append("w/tail.wav")
open("w/list.txt","w").write("".join(f"file '{os.path.abspath(x)}'\n" for x in lst))
AUDIO = "ahwar_audio.mp3"
subprocess.run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i","w/list.txt","-c:a","pcm_s16le","w/raw.wav"],check=True)
_m = subprocess.run(["ffmpeg","-nostats","-i","w/raw.wav","-af","loudnorm=I=-16:TP=-2.5:LRA=11:print_format=json","-f","null","-"],capture_output=True,text=True).stderr
_j = json.loads(_m[_m.rindex("{"):_m.rindex("}")+1])
_af = ("loudnorm=I=-16:TP=-2.5:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true,alimiter=limit=0.72:level=false" % (_j["input_i"],_j["input_tp"],_j["input_lra"],_j["input_thresh"],_j["target_offset"]))
subprocess.run(["ffmpeg","-y","-v","error","-i","w/raw.wav","-af",_af,"-codec:a","libmp3lame","-b:a","96k",AUDIO],check=True)
TOTAL = _dur(AUDIO)
print("audio total", TOTAL, flush=True)
Q = ["reeds marsh water sunrise mist","small boat on calm water reeds","reed house hut water","fishing net water boat empty",
"misty river dawn reeds","old paper note handwritten closeup","reeds dense wind close","tea glass steam table",
"water buffalo in marsh","old notebook pages turning","buffalo wading water","green still water reeds reflection",
"morning bread table","tea pouring glass","dates basket table","sunset water reeds silhouette",
"old key on table closeup","reed canoe paddle water","basket of dates","evening village lamp light",
"night lantern light water reeds","boat on river at night","reeds in wind dusk","hands map old paper",
"oil lamp flame closeup","old wooden door lock","dark water night reflection","paddle splash water slow",
"fog over marsh morning","reed house morning light","fishing boat silhouette sunrise","old map table lantern",
"old key lock door","storage hut wooden door","night water ripples","mud brick wall old house",
"dark corridor lamp light","old notebook ink writing","stone door old","lantern in dark room",
"water flowing channel","rusty metal lever","dark water cave","footsteps stairs dark",
"small island reeds evening","water buffalo calm","fire campfire night reeds","fish net hanging drying",
"night boat lantern river","reeds moonlight","old stamp seal wax","paper wax seal closeup",
"river bank morning mist","tea kettle fire outdoors","wooden boat water morning","night stars water reeds",
"large boat river dusk","lantern boat river night","dark water ripples"]
for _k,_q in {5:"wax seal old letter closeup",14:"date palm grove river",18:"palm trees reeds sunrise",30:"reed boat marsh sunrise mist",48:"rain on river water dusk",57:"reeds sunset water calm"}.items(): Q[_k]=_q
BAD = re.compile(r"envelope|putting-a-paper|frozen|snow|winter|-ice-|persian|iran|vendor|banana|market|in-the-sea|-sea-|island|ocean|coast|beach|hands|person-writing|ring-|sign-|illuminated|lit-up|lighted|vietnam|hyderabad|diya|hotel|corridor|tattoo|diver|dining|food|melon|bread|stone-house|log-house|rustic-stone|underpass|fruit|basket|map|globe|blueprint|typewriter|typing|canal|docked-at-night|at-night|waterfront|aerial-view-of-abandoned|ruins|alley|lantern|festival|bosphorus|chapel|barn|autumn|spice|bazaar|french|austria|cruise|mount|harbor|harbour|pumpkin|archway|bridge|city|kayak|canoe|huts|village|ferry|bonfire|candle|torch|cave|gutter|drill|gun|keyboard|film|dome|cathedral|castle|palace|church|tower|china|chinese|jiufen|vienna|paris|parisian|ganges|turk|malatya|los-angeles|angeles|tropical|jungle|forest|mansion|temple|mosque|pagoda|japan|kyoto|tokyo|europe|london|new-york|swiss|alps|bali|indonesia|asian|chinese|japan|korea|thai|india|african|europe|church|temple|snow|christmas|ski|face|portrait|smil|laugh|child|kid|baby|girl|boy|woman|women|man-|-man|men|people|crowd|couple|family|group|team|student|wedding|dance|party", re.I)
pieces = json.load(open("ahwar_pieces.json", encoding="utf-8"))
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
    for qq in (q, "old house interior dim", "night road empty"):
        r = requests.get("https://api.pexels.com/videos/search", headers=H,
            params={"query": qq, "orientation": "landscape", "per_page": 15, "size": "medium"}, timeout=40)
        if r.ok and r.json().get("videos"): return r.json()["videos"]
    return []
def pick(videos):
    for v in videos:
        if v["id"] in used or v.get("duration", 0) < 5 or BAD.search(v.get("url","")): continue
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
        for fq in ("water buffalo marsh","reeds wind water","misty river reeds","rain on water","calm water sunrise","dark clouds sky","desert dunes wind","night sky stars","palm trees river","empty road dusk","old wooden door","rain on window","candlelight shadows wall"):
            r = requests.get("https://api.pexels.com/videos/search", headers=H, params={"query": fq, "orientation": "landscape", "per_page": 30, "size": "medium"}, timeout=40)
            vids2 = r.json().get("videos", []) if r.ok else []
            v, f = pick(vids2)
            if v:
                used.add(v["id"]); fn = f"clips/c{i:02d}_0.mp4"
                open(fn, "wb").write(requests.get(f["link"], timeout=120).content); got.append(fn)
                lic.append({"piece": i, "query": fq, "pexels_id": v["id"], "page": v["url"], "by": v["user"]["name"], "by_url": v["user"]["url"], "license": "Pexels License (free commercial use, no attribution required)"})
                break
    if not got:
        raise SystemExit(f"no clip for piece {i}")
    part = dur / len(got)
    for j, fn in enumerate(got):
        seg = f"segs/s{i:02d}_{j}.mp4"
        run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", fn, "-t", f"{part:.3f}",
             "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=25,eq=brightness=0.03:gamma=1.2:saturation=0.9,setsar=1",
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
hook = "إذا گريتي هالورگة… يعني أني ما رجعت"
head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Naskh Arabic,50,&H00FFFFFF,&H000000FF,&H00101010,&H78000000,-1,0,0,0,100,100,0,0,1,3,1,2,80,80,48,1
Style: Hook,Noto Kufi Arabic,54,&H0000E0FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,8,80,80,70,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ev.insert(0, f"Dialogue: 1,{ts(0)},{ts(5)},Hook,,0,0,0,,{{\\fad(200,400)}}{hook}")
open("subs.ass", "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")
run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-i", AUDIO,
     "-vf", "ass=subs.ass:fontsdir=/usr/share/fonts/truetype/noto", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "1", "-shortest", "-movflags", "+faststart", "ahwar_video.mp4"])
os.makedirs("review", exist_ok=True)
import subprocess as _sp
open("review/loudness.txt","w").write(_sp.run(["ffmpeg","-nostats","-i","ahwar_video.mp4","-af","ebur128=peak=true","-f","null","-"],capture_output=True,text=True).stderr[-700:])
run(["ffmpeg", "-y", "-loglevel", "error", "-i", "ahwar_video.mp4", "-t", "15", "-c", "copy", "review/first15.mp4"])
for k, i in enumerate([0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 57]):
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{starts[i]+8:.1f}", "-i", "ahwar_video.mp4", "-frames:v", "1", f"review/frame_{k}_p{i}.jpg"])
# thumbnail via libass (same renderer as subtitles)
run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{starts[5]+3:.1f}", "-i", "ahwar_video.mp4", "-frames:v", "1", "thumb_base.jpg"])
open("thumb.ass", "w", encoding="utf-8").write(head.replace("Style: Hook,Noto Kufi Arabic,54","Style: Hook,Noto Kufi Arabic,120").replace("&H0000E0FF","&H0000E0FF") + "Dialogue: 0,0:00:00.00,0:00:05.00,Hook,,0,0,0,,{\\an2\\pos(640,640)}ما رجعت\n")
run(["ffmpeg", "-y", "-loglevel", "error", "-i", "thumb_base.jpg", "-vf", "eq=brightness=-0.05,ass=thumb.ass:fontsdir=/usr/share/fonts/truetype/noto", "-frames:v", "1", "-q:v", "2", "ahwar_thumb.jpg"])
run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "2", "-i", "ahwar_video.mp4", "-frames:v", "1", "review/frame_hook_2s.jpg"])
print("DONE")
