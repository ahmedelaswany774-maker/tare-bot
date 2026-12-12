"""The ready-WAV path must replace TTS, not run after it.

Two things broke before this test existed:
  * the WAV build ran AFTER the Fish call, so every episode paid for Fish and took
    the licensing risk, and a Fish failure killed the run before the WAV path ran;
  * the duration returned was the arithmetic sum, not the real length of the file,
    so the render cut the last ~0.9s of audio off every episode.
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "story_youtube_uploader.py"


def load_build_fn():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_audio_from_wavs"]
    if not fn:
        raise AssertionError("build_audio_from_wavs is gone")
    ns = {"json": json, "os": os, "shutil": shutil, "subprocess": subprocess, "Path": Path}
    exec(compile(ast.Module(body=fn, type_ignores=[]), "<fn>", "exec"), ns)
    return ns["build_audio_from_wavs"]


def make_package(root, lines):
    wav = Path(root) / "wav"
    wav.mkdir(parents=True, exist_ok=True)
    entries = []
    cursor = 0.0
    for i, dur in enumerate(lines, start=1):
        p = wav / ("line_%03d.wav" % i)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "sine=frequency=%d:duration=%s" % (300 + i * 40, dur),
                        "-ar", "44100", "-ac", "1", str(p)], check=True)
        entries.append({"index": i, "file": p.name, "start": cursor, "duration": dur})
        cursor += dur + 0.4
    timeline = Path(root) / "timeline.json"
    timeline.write_text(json.dumps({"lines": entries, "total_duration": cursor}), encoding="utf-8")
    return wav, timeline


class WavAudioPath(unittest.TestCase):
    def test_tts_is_skipped_before_it_runs(self):
        """The WAV branch must come first at module level, not after the TTS try."""
        src = SOURCE.read_text(encoding="utf-8")
        wav_at = src.index("\nif WAV_DIR:")
        call_at = src.index("\n            _make_audio_fish()")   # the call, not the def
        self.assertGreater(call_at, wav_at,
                           "the Fish call must sit after the WAV branch, inside its else")
        between = src[wav_at:call_at]
        self.assertIn("\nelse:", between,
                      "the TTS block must be guarded by an else on the WAV check")
        self.assertNotIn("_make_audio_fish()", src[src.index("\nif WAV_DIR:"):between.index("\nelse:")],
                         "nothing may call Fish before the WAV branch")

    def test_duration_is_the_real_file_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav, timeline = make_package(tmp, [1.2, 0.8])
            out = Path(tmp) / "story.mp3"
            info = load_build_fn()(str(wav), str(timeline), str(out))
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "default=nw=1:nk=1", str(out)],
                                   capture_output=True, text=True, check=True).stdout.strip()
            real = float(probe)
            self.assertAlmostEqual(info["duration"], real, delta=0.05,
                                   msg="returned duration must match the produced file")
            self.assertIn("timeline_duration", info)

    def test_single_line_is_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav, timeline = make_package(tmp, [0.9])
            out = Path(tmp) / "story.mp3"
            info = load_build_fn()(str(wav), str(timeline), str(out))
            self.assertEqual(info["mode"], "single")
            self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
