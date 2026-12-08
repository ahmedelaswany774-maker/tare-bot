"""Kaggle kernel: يولّد مقطع فيديو متحرك لكل مشهد من خطة الحلقة.

EXPERIMENTAL — أول تشغيل حقيقي لازم يتأكد منه: أسماء الموديل وواجهة diffusers
بتتغير، والسكربت بيفشل بصوت عالي لو الموديل مش موجود بدل ما يطلع فريمات ثابتة.

المدخلات (بتتنسخ جنب السكربت عن طريق original_line/generate_scenes.py):
  scenes.json  -> {"scenes":[{"id","shot","duration_s","seed"}...]}
المخرجات:
  /kaggle/working/clips/<id>.mp4
  /kaggle/working/clips/provenance.json
"""
import json
import os
import subprocess

import torch

OUT = "/kaggle/working/clips"
os.makedirs(OUT, exist_ok=True)

with open("scenes.json", encoding="utf-8") as f:
    plan = json.load(f)

MODEL = os.environ.get("WAN_MODEL", "Wan-AI/Wan2.2-TI2V-5B")
FPS = 24

from diffusers import WanPipeline  # noqa: E402
from diffusers.utils import export_to_video  # noqa: E402

pipe = WanPipeline.from_pretrained(MODEL, torch_dtype=torch.bfloat16)
pipe.to("cuda")
pipe.enable_model_cpu_offload()

provenance = {"generator": "kaggle-wan2.2-ti2v-5b", "model": MODEL, "clips": {}}

for scene in plan["scenes"]:
    sid = scene["id"]
    seconds = float(scene.get("duration_s", 5))
    num_frames = int(min(seconds, 5.0) * FPS)  # الموديل بيدعم ~5 ث للمقطع الواحد
    frames = pipe(
        prompt=scene["shot"],
        negative_prompt="text, captions, watermark, logo, still image, freeze frame, blur, morphing faces",
        height=720,
        width=1280,
        num_frames=num_frames,
        guidance_scale=5.0,
        generator=torch.Generator("cuda").manual_seed(int(scene.get("seed", 7))),
    ).frames[0]

    raw = os.path.join(OUT, f"{sid}.mp4")
    export_to_video(frames, raw, fps=FPS)
    # صوت مش موجود في المقاطع، والفيديو لازم يكون yuv420p عشان الكونكات
    final = os.path.join(OUT, f"{sid}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-an",
                    "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", final], check=True)
    provenance["clips"][sid] = {
        "generator": "kaggle-wan2.2-ti2v-5b",
        "model": MODEL,
        "seed": int(scene.get("seed", 7)),
        "prompt_sha": scene["prompt_sha"],
        "seconds": round(num_frames / FPS, 2),
    }
    print("done", sid)

with open(os.path.join(OUT, "provenance.json"), "w", encoding="utf-8") as f:
    json.dump(provenance, f, ensure_ascii=False, indent=1)
