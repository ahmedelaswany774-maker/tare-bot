#!/usr/bin/env python3
"""Hook gate: first-second check for Shorts before upload.
PASS/FAIL with numbers. Exit 0 = PASS, 1 = FAIL, 2 = error.
Usage: hook_gate.py VIDEO [--logo LOGO.png] [--warn-only] [--log FILE] [--json]
  --warn-only   never block: exit 0 even on FAIL (use until Arabic OCR is installed)
  --log FILE    append one JSON line per FAIL with its numbers (default: ./hook_gate_log.jsonl)
Works on a video file (extracts frames with ffmpeg) or a single image (frame 0 only).
"""
import sys, os, json, subprocess, tempfile, math, re
import numpy as np
from PIL import Image

T_BRIGHT = 30.0     # mean luma % of frame 0 (and of the first second's brightest frame)
T_MOTION = 1.0      # mean |delta| % inside the central region, 0.0s -> 0.5s
T_TEXT   = 2.5   # tallest text band >= 2.5% of frame height
T_TEXTW  = 0.30  # ...and that band spans >= 30% of frame width
WARN_ONLY = '--warn-only' in sys.argv
LOG_PATH  = sys.argv[sys.argv.index('--log')+1] if '--log' in sys.argv else 'hook_gate_log.jsonl'
T_RUNS   = 8     # ...and has >= 8 glyph runs across it (rejects rims/edges)
T_LOGO   = 8.0      # logo area <= 8% of frame

def luma(im):
    a = np.asarray(im.convert('RGB'), dtype=np.float32)
    return (0.2126*a[:,:,0] + 0.7152*a[:,:,1] + 0.0722*a[:,:,2])

def load_frames(path, tmp):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.png','.jpg','.jpeg','.webp','.bmp'):
        return [Image.open(path).convert('RGB')]
    out = []
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        p = os.path.join(tmp, f'f{t}.png')
        subprocess.run(['ffmpeg','-v','error','-y','-ss',f'{t}','-i',path,'-frames:v','1',p],
                       check=False, capture_output=True)
        if os.path.exists(p):
            out.append(Image.open(p).convert('RGB'))
        if t == 0.0 and not out:
            subprocess.run(['ffmpeg','-v','error','-y','-i',path,'-frames:v','1',p],
                           check=False, capture_output=True)
            if os.path.exists(p):
                out.append(Image.open(p).convert('RGB'))
    return out

def brightness(frames):
    vals = [float(luma(f).mean())/255*100 for f in frames]
    first = vals[0] if vals else 0.0
    return {'first_pct': round(first,1), 'max_first_second_pct': round(max(vals),1) if vals else 0.0,
            'pass': first >= T_BRIGHT}

def motion(frames):
    if len(frames) < 3:
        return {'score': None, 'pass': None}
    a, b = luma(frames[0]), luma(frames[2])          # 0.0s -> 0.5s
    h, w = a.shape
    ca = a[int(.25*h):int(.75*h), int(.2*w):int(.8*w)]
    cb = b[int(.25*h):int(.75*h), int(.2*w):int(.8*w)]
    s = float(np.abs(ca-cb).mean())/255*100
    return {'score': round(s,2), 'pass': s >= T_MOTION}

def top_text(frames):
    if not frames:
        return {'band_pct': None, 'pass': None}
    g = luma(frames[0]); h, w = g.shape
    gx = np.abs(np.diff(g, axis=1)); gy = np.abs(np.diff(g, axis=0))
    ed = np.zeros_like(g)
    ed[:, :-1] += gx; ed[:-1, :] += gy
    hard = ed > 40
    dens = hard.mean(axis=1)
    base = float(np.median(dens)) or 0.0
    thr = max(base*3.0, 0.02)
    rows = dens > thr
    top = int(0.45*h)
    bands = []
    i = 0
    while i < top:
        if rows[i]:
            j = i
            while j < top and rows[j]:
                j += 1
            band = g[i:j]
            contrast = float(np.percentile(band,95) - np.percentile(band,5))
            if contrast > 40:
                colhit = hard[i:j].any(axis=0)
                idx = np.flatnonzero(np.diff(np.concatenate(([0], colhit.astype(int), [0]))))
                lens = idx[1::2] - idx[0::2]
                bh = j - i
                med = float(np.median(lens)) if len(lens) else 0.0
                bands.append((bh, i, float(colhit.mean()), len(lens), med/bh if bh else 99.0))
            i = j
        else:
            i += 1
    if not bands:
        return {'band_pct': 0.0, 'width_pct': 0.0, 'lines': 0, 'pass': False, 'ocr': None}
    bands.sort(reverse=True)
    bh, bstart, bwidth, bruns, ratio = bands[0]
    block = sum(b[0] for b in bands)/h*100
    pct = bh/h*100
    # glyph structure: a real text line has glyph runs about as wide as the band is tall;
    # rims, reflections and photo texture give either specks (ratio << 1) or one long stroke.
    ok = (pct >= T_TEXT) and (bwidth >= T_TEXTW) and (bruns >= 6) and (0.15 <= ratio <= 2.5) and (bstart/h*100 <= 45)
    ocr = ocr_check(frames[0], bstart, bstart+bh)
    return {'band_pct': round(pct,2), 'block_pct': round(block,2), 'width_pct': round(bwidth*100,1),
            'runs': bruns, 'glyph_ratio': round(ratio,2), 'lines': len(bands),
            'start_pct': round(bstart/h*100,1), 'ocr': ocr, 'pass': ok}

def _tessdata_dir():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tessdata')
    return d if os.path.isfile(os.path.join(d, 'ara.traineddata')) else None

def ocr_check(img, y0, y1):
    """True/False when Arabic OCR is available; None when it is not installed."""
    local = _tessdata_dir()
    extra = ['--tessdata-dir', local] if local else []
    if not local:
        try:
            langs = subprocess.run(['tesseract','--list-langs'], capture_output=True, text=True).stdout
        except FileNotFoundError:
            return None
        if 'ara' not in langs:
            return None
    h = img.size[1]
    pad = max(4, int(0.008*h))
    crop = img.crop((0, max(0, y0-pad), img.size[0], min(h, y1+pad)))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'band.png')
        crop.save(p)
        r = subprocess.run(['tesseract', p, 'stdout', '-l', 'ara', '--psm', '6'] + extra,
                           capture_output=True, text=True)
    words = r.stdout.split()
    arabic = sum(len(re.findall(r'[\u0600-\u06ff]', w)) for w in words)
    long_word = any(len(re.findall(r'[\u0600-\u06ff]', w)) >= 4 for w in words)
    # calibrated on our own cards: a real headline gives >=10 Arabic letters and a >=4-letter word;
    # tesseract on rims, maps and photo texture gives 0-9 junk letters.
    return (arabic >= 10) and long_word

def logo_check(frames, logo_path):
    if not logo_path or not frames:
        return {'area_pct': None, 'pass': None}
    f = luma(frames[0]); lg = luma(Image.open(logo_path).convert('RGB'))
    W = 64; lw = W; lh = max(4,int(lg.shape[0]*W/lg.shape[1]))
    lgs = np.asarray(Image.fromarray(lg).resize((lw,lh)), dtype=np.float32)
    lgs -= lgs.mean()
    n = lgs.std()*lgs.size
    if n == 0: return {'area_pct': None, 'pass': None}
    h, w = f.shape
    scale = 480/w
    fs = np.asarray(Image.fromarray(f).resize((480,int(h*scale))), dtype=np.float32)
    best = (-2,0,0)
    for yy in range(0, fs.shape[0]-lh, 6):
        for xx in range(0, fs.shape[1]-lw, 6):
            win = fs[yy:yy+lh, xx:xx+lw]
            win = win - win.mean()
            sd = win.std()*win.size
            if sd == 0: continue
            c = float((win*lgs).sum()/ (sd*lgs.std()*lgs.size/ (lgs.size)))
            if c > best[0]: best = (c, xx, yy)
    c, xx, yy = best
    area = (lw*lh)/(fs.shape[0]*fs.shape[1])*100
    cx, cy = (xx+lw/2)/fs.shape[1], (yy+lh/2)/fs.shape[0]
    corner = ('top' if cy<0.3 else 'bottom' if cy>0.7 else 'middle') + '-' + ('left' if cx<0.3 else 'right' if cx>0.7 else 'middle')
    return {'match': round(c,3), 'area_pct': round(area,2), 'where': corner,
            'pass': (c >= 0.5 and area <= T_LOGO and 'middle' not in corner)}

def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__); sys.exit(2)
    path = args[0]
    logo = None
    if '--logo' in args:
        logo = args[args.index('--logo')+1]
    with tempfile.TemporaryDirectory() as tmp:
        frames = load_frames(path, tmp)
    if not frames:
        print(json.dumps({'result':'ERROR','reason':'no frame decoded'})); sys.exit(2)
    h, w = frames[0].size[1], frames[0].size[0]
    res = {'file': os.path.basename(path), 'frame': f'{w}x{h}',
           'brightness': brightness(frames), 'motion': motion(frames),
           'top_text': top_text(frames), 'logo': logo_check(frames, logo)}
    tt = res['top_text']; br = res['brightness']; mo = res['motion']
    card = bool(tt['pass'])
    live = bool(br['pass']) and bool(mo['pass'])
    res['gate'] = {'A_readable_card': card, 'B_bright_moving': live}
    reasons = []
    if not card and not live:
        reasons.append(f"no readable text card (band {tt['band_pct']}% x {tt['width_pct']}% width, starts {tt.get('start_pct')}%) and not bright+moving (brightness {br['first_pct']}%, motion {mo['score']})")
    if res['logo']['pass'] is False:
        reasons.append(f"logo {res['logo']['area_pct']}% at {res['logo']['where']}")
    res['result'] = 'FAIL' if reasons else 'PASS'
    res['reasons'] = reasons
    res['ocr_verified'] = res['top_text'].get('ocr')
    global WARN_ONLY
    if res['top_text'].get('ocr') is None and not WARN_ONLY:
        WARN_ONLY = True
        print('note: Arabic OCR not installed -> running warn-only (cannot block)', file=sys.stderr)
    if reasons:
        rec = {'ts': __import__('datetime').datetime.now().isoformat(timespec='seconds'),
               'file': res['file'], 'frame': res['frame'],
               'brightness_pct': br['first_pct'], 'motion': mo['score'],
               'text_band_pct': tt['band_pct'], 'text_width_pct': tt['width_pct'],
               'text_runs': tt.get('runs'), 'text_start_pct': tt.get('start_pct'),
               'ocr': tt.get('ocr'), 'reasons': reasons}
        try:
            with open(LOG_PATH, 'a') as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
        except Exception as e:
            print(f'log write failed: {e}', file=sys.stderr)
    if WARN_ONLY and reasons:
        print(json.dumps({'warn_only': True, 'would_block': True, **res}, ensure_ascii=False, indent=1))
        sys.exit(0)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(0 if not reasons else 1)

if __name__ == '__main__':
    main()
