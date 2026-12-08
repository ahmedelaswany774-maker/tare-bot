"""يبعت خطة المشاهد لـ Kaggle، ينزّل المقاطع المولّدة، ويكتب provenance.

بيحتاج KAGGLE_USERNAME/KAGGLE_KEY. لو مش موجودين، الحلقة بتوقف — مفيش بديل
ستوك ولا صور ثابتة، وده المقصود.

    python -m original_line.generate_scenes --episode content/original/ep-001
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .scenes import load_plan, prompt_sha

WORKER = Path(__file__).resolve().parents[1] / "kaggle_worker"
POLL_SECONDS = 30
TIMEOUT_SECONDS = 4 * 60 * 60


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", required=True)
    ap.add_argument("--limit", type=int, default=0, help="جرّب أول N مشهد بس")
    args = ap.parse_args(argv)
    ep = Path(args.episode).resolve()

    user = os.environ.get("KAGGLE_USERNAME")
    key = os.environ.get("KAGGLE_KEY")
    if not user or not key:
        raise SystemExit("❌ KAGGLE_USERNAME/KAGGLE_KEY مش موجودين: مفيش توليد مشاهد، ومفيش بديل.")

    plan = load_plan(ep)
    scenes = plan["scenes"][: args.limit or None]
    payload = {"scenes": [{"id": s["id"], "shot": s["shot"],
                           "duration_s": s.get("duration_s", 5),
                           "seed": 1000 + i,
                           "prompt_sha": prompt_sha(s["shot"])} for i, s in enumerate(scenes)]}

    kernel_id = f"{user}/tare-bot-wan-scenes"
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(WORKER / "wan_scenes.py", tmp)
        meta = (WORKER / "kernel-metadata.json").read_text(encoding="utf-8")
        meta = meta.replace("__KAGGLE_USERNAME__", user).replace('"code_file": "render_video.py"',
                                                                 '"code_file": "wan_scenes.py"')
        (Path(tmp) / "kernel-metadata.json").write_text(meta, encoding="utf-8")
        (Path(tmp) / "scenes.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        push = _run(["kaggle", "kernels", "push", "-p", tmp])
        if push.returncode != 0:
            raise SystemExit(f"❌ فشل رفع الـ kernel: {push.stderr or push.stdout}")

        deadline = time.time() + TIMEOUT_SECONDS
        while time.time() < deadline:
            st = _run(["kaggle", "kernels", "status", kernel_id])
            status = (st.stdout or "").strip().lower()
            print("kernel:", status)
            if "complete" in status:
                break
            if "error" in status or "failed" in status:
                raise SystemExit("❌ الـ kernel فشل — شوف اللوج في Kaggle.")
            time.sleep(POLL_SECONDS)
        else:
            raise SystemExit("❌ الـ kernel عدّى الوقت المسموح.")

        out = _run(["kaggle", "kernels", "output", kernel_id, "-p", str(ep / "scenes" / "clips")])
        if out.returncode != 0:
            raise SystemExit(f"❌ فشل تنزيل المخرجات: {out.stderr or out.stdout}")

    prov = ep / "scenes" / "clips" / "provenance.json"
    if not prov.exists():
        raise SystemExit("❌ مفيش provenance في مخرجات الـ kernel — مفيش دليل توليد، الحلقة مرفوضة.")
    print(json.dumps({"clips": len(json.loads(prov.read_text(encoding='utf-8')).get("clips", {}))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
