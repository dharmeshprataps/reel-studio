import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError
from clip_pipeline.youtube import download_youtube, download_youtube_audio, inspect_youtube, normalize_youtube_url


class YoutubeUrlTests(unittest.TestCase):
    def test_supported_video_urls_normalize_and_drop_tracking(self):
        for url in [
            "https://youtu.be/pH1uKVhq3yM?si=tracking",
            "https://www.youtube.com/watch?v=pH1uKVhq3yM&list=playlist&t=2",
            "https://m.youtube.com/shorts/pH1uKVhq3yM",
            "https://youtube.com/live/pH1uKVhq3yM",
        ]:
            with self.subTest(url=url):
                self.assertEqual(normalize_youtube_url(url), "https://www.youtube.com/watch?v=pH1uKVhq3yM")

    def test_foreign_ambiguous_or_authenticated_urls_rejected(self):
        for url in [
            "https://youtube.com.evil.test/watch?v=pH1uKVhq3yM",
            "https://evil.test/youtu.be/pH1uKVhq3yM",
            "https://user:secret@youtube.com/watch?v=pH1uKVhq3yM",
            "https://youtube.com:443/watch?v=pH1uKVhq3yM",
            "http://youtu.be/pH1uKVhq3yM",
            "https://youtube.com/playlist?list=example",
            "https://youtube.com/watch?v=pH1uKVhq3yM&v=pH1uKVhq3yM",
            "https://youtu.be/pH1uKVhq3yM/another",
            "https://youtube.com/watch?v=short", "https://youtu.be/pH1uKVhq3yM\n",
        ]:
            with self.subTest(url=url), self.assertRaises(PipelineError):
                normalize_youtube_url(url)


class YoutubeDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.url = "https://youtu.be/pH1uKVhq3yM?si=tracking"
        self.info = {"id": "pH1uKVhq3yM", "title": "Video", "uploader": "Creator", "duration": 60,
                     "formats": [{"vcodec": "h264", "acodec": "aac"}]}
        command = patch("clip_pipeline.youtube._yt_dlp_command", return_value=["yt-dlp"])
        command.start()
        self.addCleanup(command.stop)

    def test_metadata_preflight_download_and_curated_result(self):
        def run(command, *, timeout):
            if "--dump-single-json" in command:
                return json.dumps(self.info)
            target = self.root / "source.mkv"
            target.write_bytes(b"fake media")
            return json.dumps(str(target)) + "\n"
        with patch("clip_pipeline.youtube._run_downloader", side_effect=run) as runner:
            result = download_youtube(self.url, self.root)
        self.assertEqual(result["video_id"], "pH1uKVhq3yM")
        self.assertEqual(result["canonical_url"], "https://www.youtube.com/watch?v=pH1uKVhq3yM")
        self.assertEqual(json.loads(Path(result["metadata_path"]).read_text()), result)
        self.assertIn("--no-overwrites", runner.call_args_list[1].args[0])
        self.assertIn("after_move:%(filepath)j", runner.call_args_list[1].args[0])
        self.assertFalse((self.root / ".download.lock").exists())

    def test_duration_live_audio_and_id_fail_before_download(self):
        for changes in [{"duration": 8000}, {"duration": float("nan")}, {"duration": None},
                        {"is_live": True}, {"live_status": "is_upcoming"}, {"id": "other-id"},
                        {"formats": [{"vcodec": "h264", "acodec": "none"}]}]:
            with self.subTest(changes=changes):
                info = {**self.info, **changes}
                with patch("clip_pipeline.youtube._run_downloader", return_value=json.dumps(info)) as runner:
                    with self.assertRaises(PipelineError):
                        download_youtube(self.url, self.root)
                self.assertEqual(runner.call_count, 1)
                self.assertFalse((self.root / ".download.lock").exists())

    def test_existing_directory_never_touched(self):
        target = self.root / "source.mp4"
        target.write_bytes(b"keep")
        with patch("clip_pipeline.youtube._run_downloader") as runner:
            with self.assertRaises(PipelineError):
                download_youtube(self.url, self.root)
        runner.assert_not_called()
        self.assertEqual(target.read_bytes(), b"keep")

    def test_reported_path_must_be_inside_download_directory(self):
        outside = self.root.parent / "outside.mp4"
        with patch("clip_pipeline.youtube._run_downloader", side_effect=[json.dumps(self.info), json.dumps(str(outside))]):
            with self.assertRaises(PipelineError):
                download_youtube(self.url, self.root)

    def test_downloader_failures_are_bounded_and_sanitize_query_strings(self):
        from clip_pipeline.youtube import _run_downloader
        result = subprocess.CompletedProcess(["yt-dlp"], 1, "", "ERROR https://video.example/file?secret=signed query failed")
        with patch("clip_pipeline.youtube.subprocess.run", return_value=result) as run:
            with self.assertRaises(PipelineError) as exc:
                _run_downloader(["yt-dlp"], timeout=120)
        self.assertNotIn("secret=signed", str(exc.exception))
        self.assertEqual(run.call_args.kwargs["timeout"], 120)

    def test_inspection_excludes_signed_media_and_keeps_language_options(self):
        info = {**self.info, "language": "hi", "url": "https://media.test/?secret=token",
                "subtitles": {"en": [{"url": "https://captions.test/?signature=secret"}]},
                "automatic_captions": {"hi": []}}
        with patch("clip_pipeline.youtube._run_downloader", return_value=json.dumps(info)) as runner:
            result = inspect_youtube(self.url)
        self.assertEqual(result["language"], "hi")
        self.assertEqual(result["subtitle_languages"], ["en"])
        self.assertEqual(result["automatic_caption_languages"], ["hi"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(runner.call_count, 1)

    def test_audio_download_uses_audio_only_format_and_curated_metadata(self):
        def run(command, *, timeout):
            if "--dump-single-json" in command:
                return json.dumps(self.info)
            destination = self.root / "audio.webm"
            destination.write_bytes(b"compressed audio")
            return json.dumps(str(destination)) + "\n"
        with patch("clip_pipeline.youtube._run_downloader", side_effect=run) as runner:
            result = download_youtube_audio(self.url, self.root)
        actual = runner.call_args_list[-1].args[0]
        self.assertEqual(actual[actual.index("--format") + 1], "bestaudio")
        self.assertEqual(result["media_kind"], "audio")
        self.assertEqual(result["downloaded_bytes"], len(b"compressed audio"))
        self.assertEqual(json.loads(Path(result["metadata_path"]).read_text()), result)
        self.assertNotIn("--cookies", actual)

    def test_audio_download_rejects_paths_outside_dedicated_directory(self):
        with patch("clip_pipeline.youtube._run_downloader", side_effect=[json.dumps(self.info), json.dumps("/tmp/outside.webm")]):
            with self.assertRaisesRegex(PipelineError, "outside"):
                download_youtube_audio(self.url, self.root)


if __name__ == "__main__":
    unittest.main()
