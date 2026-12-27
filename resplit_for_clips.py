#!/usr/bin/env python3
"""Re-cut a shot plan so every shot fits one generated clip.

The Wan model caps a clip at 121 frames = 5.0417 s at 24 fps. A shot longer than
that cannot be one clip, and render_video.py's answer to the shortfall (repeating
the whole set) is the defect in issue #80. So: split every shot into ceil(d/CLIP)
equal parts and inherit the parent's prompt; the renderer trims each clip to its part.

  python3 resplit_for_clips.py saja6_timeline_plan_prompts.csv 647
"""
import csv, math, sys
CLIP = 121 / 24.0

def main(src, total):
    total = float(total)
    rows = list(csv.DictReader(open(src)))
    out = []
    for r in rows:
        t0, t1 = float(r['est_t_in']), float(r['est_t_out'])
        d = t1 - t0
        n = max(1, math.ceil(d / CLIP))
        step = d / n
        for k in range(n):
            a = t0 + k * step
            b = a + step if k < n - 1 else t1
            o = dict(r)
            o['parent_shot'] = r['shot_no']
            o['part'] = f"{k+1}/{n}"
            o['est_t_in'] = f"{a:.2f}"
            o['est_t_out'] = f"{b:.2f}"
            o['est_dur'] = f"{b-a:.2f}"
            o['clip_seconds'] = f"{CLIP:.4f}"
            out.append(o)
    for i, o in enumerate(out, 1):
        o['shot_no'] = str(i)
        o['shot_key'] = f"S{i:03d}"
    capacity = len(out) * CLIP
    dst = src.replace('.csv', '_clips.csv')
    with open(dst, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    long = [o for o in out if float(o['est_dur']) > CLIP + 1e-6]
    print(f"{dst}: shots {len(rows)} -> {len(out)} · capacity {capacity:.2f}s vs {total:.2f}s "
          f"({'COVERS' if capacity >= total else 'SHORT'}) · over-cap {len(long)}")
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
