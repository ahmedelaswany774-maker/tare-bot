import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RecoveryContractTests(unittest.TestCase):
    def setUp(self):
        self.story_workflow = (ROOT / ".github/workflows/story-bot.yml").read_text(encoding="utf-8")
        self.recovery_workflow = (ROOT / ".github/workflows/recover-upload.yml").read_text(encoding="utf-8")
        self.uploader = (ROOT / "story_youtube_uploader.py").read_text(encoding="utf-8")
        self.series_manifest = json.loads((ROOT / "content/series/real_stories.json").read_text(encoding="utf-8"))
        self.growth_policy = json.loads((ROOT / "content/strategy/growth_policy.json").read_text(encoding="utf-8"))
        self.short_uploader = (ROOT / "short_youtube_uploader.py").read_text(encoding="utf-8")

    def test_production_artifact_contains_recovery_files(self):
        self.assertIn("name: story-${{ github.run_id }}", self.story_workflow)
        self.assertIn("story.mp4", self.story_workflow)
        self.assertIn("story_metadata.json", self.story_workflow)
        self.assertIn("upload_state.json", self.story_workflow)

    def test_recovery_downloads_matching_production_artifact(self):
        self.assertIn('gh run download "$RUN_ID" -n "story-$RUN_ID" -D recovery', self.recovery_workflow)
        self.assertNotIn('gh run download "$RUN_ID" -n story-bundle', self.recovery_workflow)

    def test_all_recovery_actions_are_sha_pinned(self):
        self.assertIn("actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683", self.recovery_workflow)
        self.assertIn("actions/setup-python@0b93645e9fea7318ecaed2b359559ac225c90a2b", self.recovery_workflow)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", self.recovery_workflow)
        self.assertNotIn("actions/checkout@v4", self.recovery_workflow)
        self.assertNotIn("actions/setup-python@v5", self.recovery_workflow)
        self.assertNotIn("actions/upload-artifact@v4", self.recovery_workflow)

    def test_series_manifest_has_ordered_sourced_episodes(self):
        episodes = self.series_manifest["episodes"]
        self.assertGreaterEqual(len(episodes), 3)
        self.assertEqual([episode["episode_number"] for episode in episodes], [1, 2, 3])
        for episode in episodes:
            self.assertTrue(episode["title"])
            self.assertTrue(episode["opening_hook"])
            self.assertTrue(episode["thumbnail_text"])
            self.assertLessEqual(len(episode["thumbnail_text"]), 20)
            self.assertGreaterEqual(len(episode["sources"]), 1)
            self.assertTrue(all(source["url"].startswith("https://") for source in episode["sources"]))
            self.assertGreaterEqual(episode["target_words"], 4000)

    def test_uploader_uses_selected_episode_not_random_theme(self):
        self.assertIn("SERIES_MANIFEST_PATH", self.uploader)
        self.assertIn("EPISODE_NUMBER", self.uploader)
        self.assertIn("load_episode()", self.uploader)
        self.assertIn("opening_hook", self.uploader)
        self.assertIn("thumbnail_text", self.uploader)
        self.assertIn("playlist_title", self.uploader)
        self.assertNotIn("random.choice", self.uploader)

    def test_growth_policy_is_continuous_and_non_random(self):
        self.assertEqual(self.growth_policy["status"], "active_until_explicit_user_change")
        self.assertFalse(self.growth_policy["publishing"]["allow_random_topics"])
        self.assertTrue(self.growth_policy["publishing"]["require_explicit_episode_selection"])
        self.assertEqual(self.growth_policy["publishing"]["posts_per_day"], 4)
        self.assertEqual(self.growth_policy["publishing"]["long_videos_per_week"], 28)
        self.assertEqual(len(self.growth_policy["publishing"]["daily_slots"]), 4)
        self.assertIn("content/strategy/growth_policy.json", self.story_workflow)
        self.assertNotIn("schedule:", self.story_workflow)
        self.assertNotIn("github.run_number % 3", self.story_workflow)

    def test_workflow_requires_explicit_episode_and_has_no_schedule(self):
        self.assertIn("workflow_dispatch:", self.story_workflow)
        self.assertIn("EPISODE_NUMBER: ${{ inputs.episode_number }}", self.story_workflow)
        self.assertNotIn("schedule:", self.story_workflow)
        self.assertNotIn("github.run_number %", self.story_workflow)
        self.assertNotIn("event_name == 'schedule'", self.story_workflow)

    def test_workflow_supports_explicit_episode_selection(self):
        self.assertIn("name: Story Bot - Series Publisher", self.story_workflow)
        self.assertIn("episode_number:", self.story_workflow)
        self.assertIn("type: choice", self.story_workflow)
        self.assertIn("strategy", self.story_workflow)
        self.assertIn("publish_short:", self.story_workflow)

    def test_xtts_voice_backend_is_optional_and_private(self):
        self.assertIn("tts_backend:", self.story_workflow)
        self.assertIn("coqui-tts", self.story_workflow)
        # **مش بنشهد على سر مش موجود** (main، ٢٣ ديسمبر ١:١٠ ص): `VOICE_REFERENCE_B64`
        # كان مذكور هنا والـworkflow ماكانش فيه — تيست بيدّى إحساس بتغطية على حاجة
        # مش موجودة. السر اتشال، والفحص اللى ليه معنى هو اللى فوقه (المسار الاختيارى).
        self.assertNotIn("voice_reference.wav\n            story_short.mp4", self.story_workflow)
        self.assertIn("TTS_BACKEND", self.uploader)
        self.assertIn("_make_audio_xtts", self.uploader)
        self.assertIn("XTTS_LANGUAGE", self.uploader)
        self.assertIn("if TTS_BACKEND == \"xtts\":", self.uploader)
        self.assertIn("سيتم إيقاف التشغيل حتى لا نرفع فيديو بصوت مختلف", self.uploader)

    def test_short_precedes_scheduled_long_video(self):
        self.assertIn("PUBLISH_DELAY_MINUTES: '30'", self.story_workflow)
        self.assertIn('"privacyStatus": privacy_status', self.uploader)
        self.assertIn('"publishAt": scheduled_publish_at', self.uploader)
        self.assertIn('"scheduled_publish_at": scheduled_publish_at', self.uploader)
        self.assertLess(self.story_workflow.index("python story_youtube_uploader.py"), self.story_workflow.index("python short_youtube_uploader.py"))

    def test_short_is_explicit_and_linked_to_long_video(self):
        self.assertIn("publish_short:", self.story_workflow)
        self.assertIn("inputs.publish_short == true", self.story_workflow)
        self.assertNotIn("event_name == 'schedule'", self.story_workflow)
        self.assertIn("related_long_video_id", self.short_uploader)
        self.assertIn("long video must be uploaded before publishing the Short", self.short_uploader)
        self.assertIn("#Shorts", self.short_uploader)

    def test_uploader_writes_recovery_state(self):
        self.assertIn('METADATA_PATH = "story_metadata.json"', self.uploader)
        self.assertIn('STATE_PATH = "upload_state.json"', self.uploader)
        self.assertIn('"status": "rendered"', self.uploader)
        self.assertIn('"status": "uploaded"', self.uploader)

    def test_render_step_writes_this_episodes_own_thumbnail(self):
        self.assertIn("def make_episode_thumbnail(", self.uploader)
        self.assertIn('os.path.join(out_dir, "thumbnail.jpg")', self.uploader)
        self.assertIn("THUMBNAIL_FILE = make_episode_thumbnail(", self.uploader)
        # the thumbnail must be rendered before the upload guard runs
        self.assertLess(
            self.uploader.index("THUMBNAIL_FILE = make_episode_thumbnail("),
            self.uploader.index("THUMBNAIL_FILE = _resolve_episode_thumbnail("),
        )
        self.assertIn("Pillow", (ROOT / "requirements.txt").read_text(encoding="utf-8"))

    def test_every_upload_uses_its_own_thumbnail_and_stops_when_missing(self):
        self.assertIn("_resolve_episode_thumbnail", self.uploader)
        self.assertIn("THUMBNAIL_PATH", self.uploader)
        self.assertIn("thumbnails().set", self.uploader)
        self.assertIn("thumbnail_file", self.uploader)
        self.assertIn("never reuses an older episode's thumbnail", self.uploader)
        self.assertIn("RUN_STARTED_AT", self.uploader)
        # the guard must run before the video is inserted, and the set call after it
        self.assertLess(
            self.uploader.index("THUMBNAIL_FILE = _resolve_episode_thumbnail"),
            self.uploader.index("request = youtube.videos().insert("),
        )
        self.assertLess(
            self.uploader.index('video_id = response.get("id")'),
            self.uploader.index("youtube.thumbnails().set("),
        )


if __name__ == "__main__":
    unittest.main()
