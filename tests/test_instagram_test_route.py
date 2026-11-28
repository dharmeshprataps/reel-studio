"""The explicit test-post entry points bind one Reel/version and cannot enable slots."""
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from clip_pipeline.library_server import LibraryHandler
from scripts.instagram_publisher import main


class InstagramTestPostEntryTests(unittest.TestCase):
    def handler(self, body):
        instagram = SimpleNamespace(test_post=Mock(return_value={"job": {"id": 7, "status": "processing"}, "schedule_enabled": False}))
        return SimpleNamespace(_guard=Mock(return_value=True), _body=Mock(return_value=body),
            server=SimpleNamespace(store=object(), instagram=instagram),
            command="POST", path="/api/instagram/reels/27/test-post", _json=Mock())

    def test_api_binds_only_the_requested_reel_and_version(self):
        handler = self.handler({"version_id": 29})
        LibraryHandler._mutation(handler)
        handler.server.instagram.test_post.assert_called_once_with(27, version_id=29)
        handler._json.assert_called_once_with(200, {"job": {"id": 7, "status": "processing"}, "schedule_enabled": False})

    def test_api_rejects_a_schedule_override_in_the_test_request(self):
        handler = self.handler({"version_id": 29, "enabled": True})
        LibraryHandler._mutation(handler)
        handler.server.instagram.test_post.assert_not_called()
        handler._json.assert_called_once_with(400, {"error": "Unknown manual test setting"})

    def test_cli_preserves_numeric_reel_and_reviewed_version_without_enabling(self):
        service = Mock()
        service.test_post.return_value = {"job": {"id": 7, "status": "processing"}, "schedule_enabled": False}
        output = io.StringIO()
        with patch("scripts.instagram_publisher.InstagramService", return_value=service), contextlib.redirect_stdout(output):
            result = main(["test-post", "27", "--version-id", "29"])
        self.assertEqual(result, 0)
        service.test_post.assert_called_once_with(27, version_id=29)
        service.save_schedule.assert_not_called()
        self.assertIn('"schedule_enabled": false', output.getvalue())

    def test_resume_api_uses_only_the_existing_job_id_and_rejects_replacements(self):
        handler = self.handler({})
        handler.path = "/api/instagram/jobs/2/resume"
        handler.server.instagram.resume = Mock(return_value={"job": {"id": 2, "status": "published"}})
        LibraryHandler._mutation(handler)
        handler.server.instagram.resume.assert_called_once_with(2)
        handler._json.assert_called_once_with(200, {"job": {"id": 2, "status": "published"}})
        handler._body.return_value = {"container_id": "another-upload"}
        handler.server.instagram.resume.reset_mock()
        handler._json.reset_mock()
        LibraryHandler._mutation(handler)
        handler.server.instagram.resume.assert_not_called()
        handler._json.assert_called_once_with(400, {"error": "Resume uses the saved container and accepts no replacements"})

    def test_resume_cli_binds_the_saved_job_without_schedule_or_upload_override(self):
        service = Mock()
        service.resume.return_value = {"job": {"id": 2, "status": "published"}}
        with patch("scripts.instagram_publisher.InstagramService", return_value=service), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["resume", "2"]), 0)
        service.resume.assert_called_once_with(2)
        service.save_schedule.assert_not_called()


if __name__ == "__main__":
    unittest.main()
