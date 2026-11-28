import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from clip_pipeline.library import LibraryError, LibraryStore


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.db = self.root / "library.sqlite3"
        self.store = LibraryStore(self.db)
        self.url = "https://www.youtube.com/watch?v=jgQH_kplVsc"

    def recipe(self, name="first", start=10, end=30, payload=b"render-one", **extra):
        folder = self.root / name
        folder.mkdir()
        (folder / "reel.mp4").write_bytes(payload)
        (folder / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nAnswer\n")
        recipe = {"source_url": self.url, "start": start, "end": end, "question": "A clear question?",
                  "output_video_path": str(folder / "reel.mp4"), "output_sha256": hashlib.sha256(payload).hexdigest(), **extra}
        path = folder / "recipe.json"
        path.write_text(json.dumps(recipe))
        return path

    def test_sources_deduplicate_youtube_tracking_urls(self):
        first = self.store.upsert_video("https://youtu.be/jgQH_kplVsc?si=tracking", title="Interview", status="queued")
        second = self.store.upsert_video(self.url, status="processing")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["url"], self.url)
        self.assertEqual(second["title"], "Interview")
        self.assertEqual(len(self.store.list_videos()), 1)
        self.assertEqual(second["rendered_reel_count"], 0)

    def test_recipe_reimport_is_idempotent_and_survives_restart(self):
        path = self.recipe()
        first = self.store.import_recipe(path)
        again = self.store.import_recipe(path)
        self.assertTrue(first["created_version"])
        self.assertFalse(again["created_version"])
        self.assertEqual(first["reel_id"], again["reel_id"])
        restarted = LibraryStore(self.db)
        source = restarted.get_video(first["video_id"])
        self.assertEqual(source["rendered_reel_count"], 1)
        self.assertEqual(source["version_count"], 1)
        self.assertEqual(restarted.media_file(first["reel_id"])[0], path.parent / "reel.mp4")

    def test_review_summary_uses_only_active_version_and_does_not_infer_audio_review(self):
        original = self.recipe(assistant_review_evidence={"caption_issues": ["Old note"]})
        first = self.store.import_recipe(original)
        payload = b"new visual version"
        revised = self.recipe("new-reviewed-version", payload=payload, revision_of=str(original), speaker_name="Guest",
            credit="Show · Published 26 Nov 2026", unrelated_large_context="x" * 100000,
            endpoint_verified_against_audio=True, full_audio_audition_claimed=False,
            assistant_review_evidence={"video_sha256": hashlib.sha256(payload).hexdigest(),
                "caption_issues": [{"severity": "material", "text": "Check the duration unit", "action": "Listen before changing it"}],
                "native_camera_flags": ["Native host reaction retained"]})
        self.store.import_recipe(revised)
        reel = self.store.list_reels()[0]
        self.assertEqual(reel["id"], first["reel_id"])
        self.assertEqual(reel["speaker_name"], "Guest")
        self.assertEqual(reel["version_count"], 2)
        self.assertEqual(reel["review_summary"]["notes"], [{"severity": "material", "text": "Check the duration unit", "detail": "Listen before changing it"}])
        self.assertTrue(reel["review_summary"]["sampled_visual_reviewed"])
        self.assertTrue(reel["review_summary"]["has_notes"])
        self.assertFalse(reel["review_summary"]["full_audio_audition"])
        self.assertNotIn("recipe_json", reel)
        self.assertLess(len(json.dumps(reel)), 5000)
        self.assertEqual(reel["status"], "draft")

    def test_stale_review_evidence_is_not_marked_sampled_reviewed(self):
        identifier = self.store.import_recipe(self.recipe(assistant_review_evidence={
            "video_sha256": "previous-version-hash", "caption_issues": ["Recheck wording"]}))["reel_id"]
        summary = self.store.get_reel(identifier)["review_summary"]
        self.assertFalse(summary["sampled_visual_reviewed"])
        self.assertFalse(summary["evidence_matches_version"])
        self.assertEqual(summary["notes"][0]["text"], "Recheck wording")

    def test_overview_counts_distinct_reels_versions_statuses_and_links_without_mutation(self):
        original = self.recipe()
        first = self.store.import_recipe(original)
        self.store.import_recipe(self.recipe("updated", payload=b"updated", revision_of=str(original),
            assistant_review_evidence={"caption_issues": ["Caption needs checking"]}))
        second = self.store.import_recipe(self.recipe("other-moment", start=40, end=60, payload=b"other moment",
            assistant_review_evidence={"native_camera_flags": ["Source host reaction"]}))
        self.store.update_reel_status(second["reel_id"], "reviewed")
        self.store.add_shared_link(first["reel_id"], "https://example.com/review", "review")
        self.store.add_shared_link(first["reel_id"], "https://example.com/alternate", "alternate")
        self.store.upsert_video("https://youtu.be/pH1uKVhq3yM", status="queued")
        before = self.store.list_videos(), self.store.list_reels()
        summary = self.store.get_overview()
        self.assertEqual((summary["sources"], summary["distinct_reels"], summary["versions"], summary["shared_links"]), (2, 2, 3, 2))
        self.assertEqual(summary["clips_with_review_notes"], 2)
        self.assertEqual(summary["clips_with_caption_notes"], 1)
        self.assertEqual(summary["reel_statuses"]["draft"], 1)
        self.assertEqual(summary["reel_statuses"]["reviewed"], 1)
        self.assertEqual(summary["source_statuses"]["queued"], 1)
        self.assertEqual(summary["source_statuses"]["completed"], 1)
        self.assertEqual(summary["full_audio_auditioned"], 0)
        self.assertEqual((self.store.list_videos(), self.store.list_reels()), before)
        self.assertEqual(LibraryStore(self.db).get_overview(), summary)

    def test_visual_rerender_creates_version_not_another_logical_reel(self):
        first = self.store.import_recipe(self.recipe())
        second = self.store.import_recipe(self.recipe("revision", payload=b"render-two", revision_of=str(self.root / "first" / "recipe.json")))
        self.assertEqual(first["reel_id"], second["reel_id"])
        source = self.store.get_video(first["video_id"])
        self.assertEqual(source["rendered_reel_count"], 1)
        self.assertEqual(source["version_count"], 2)
        reel = self.store.get_reel(first["reel_id"])
        self.assertEqual(reel["versions"][0]["revision_of_id"], first["version_id"])
        self.assertEqual(reel["local_video_path"], str(self.root / "revision" / "reel.mp4"))

    def test_unchanged_render_reimport_refreshes_review_annotations(self):
        path = self.recipe()
        first = self.store.import_recipe(path)
        recipe = json.loads(path.read_text())
        recipe.update(editorial_review={"notes": "Qualification retained; audio still needs listening.",
                                        "audio_verified": False}, needs_visual_review=True)
        path.write_text(json.dumps(recipe))
        repeated = self.store.import_recipe(path)
        self.assertFalse(repeated["created_version"])
        self.assertEqual((repeated["reel_id"], repeated["version_id"]), (first["reel_id"], first["version_id"]))
        source = self.store.get_video(first["video_id"])
        self.assertEqual((source["rendered_reel_count"], source["version_count"]), (1, 1))
        self.assertEqual(self.store.get_reel(first["reel_id"])["status"], "draft")
        with LibraryStore(self.db)._db() as db:
            saved = json.loads(db.execute("SELECT recipe_json FROM versions WHERE id=?", (first["version_id"],)).fetchone()[0])
        self.assertEqual(saved["editorial_review"], recipe["editorial_review"])
        self.assertTrue(saved["needs_visual_review"])

    def test_boundary_revision_reuses_logical_reel_and_imports_local_parent(self):
        original = self.recipe()
        revised = self.recipe("new-cut", start=11, payload=b"new-cut", revision_of=str(original))
        result = self.store.import_recipe(revised)
        reel = self.store.get_reel(result["reel_id"])
        self.assertIsNotNone(reel["versions"][0]["revision_of_id"])
        self.assertEqual(reel["start"], 11)
        self.assertEqual(self.store.get_video(result["video_id"])["rendered_reel_count"], 1)

    def test_reimporting_parent_does_not_rollback_latest_cut_or_media(self):
        original = self.recipe()
        first = self.store.import_recipe(original)
        child = self.recipe("longer-cut", end=40, payload=b"longer", revision_of=str(original))
        second = self.store.import_recipe(child)
        annotated = json.loads(original.read_text())
        annotated["editorial_review"] = {"notes": "Parent annotation refreshed", "audio_verified": False}
        original.write_text(json.dumps(annotated))
        repeated = self.store.import_recipe(original)
        self.assertEqual(first["reel_id"], second["reel_id"])
        self.assertEqual(repeated["reel_id"], first["reel_id"])
        source = self.store.get_video(first["video_id"])
        self.assertEqual((source["rendered_reel_count"], source["version_count"]), (1, 2))
        current = self.store.get_reel(first["reel_id"])
        self.assertEqual((current["start"], current["end"]), (10, 40))
        self.assertEqual([v["end"] for v in current["versions"]], [40, 30])
        self.assertEqual(self.store.media_file(first["reel_id"])[0], child.parent / "reel.mp4")
        with self.store._db() as db:
            parent = json.loads(db.execute("SELECT recipe_json FROM versions WHERE id=?", (first["version_id"],)).fetchone()[0])
        self.assertEqual(parent["editorial_review"], annotated["editorial_review"])

    def test_revision_cannot_point_to_another_source(self):
        original = self.recipe()
        first = self.store.import_recipe(original)
        revised = self.recipe("foreign-source", payload=b"other", source_url="https://youtu.be/pH1uKVhq3yM", revision_of=str(original))
        with self.assertRaisesRegex(LibraryError, "different YouTube source"):
            self.store.import_recipe(revised)
        self.assertEqual(self.store.get_video(first["video_id"])["version_count"], 1)

    def test_discovery_and_failed_runs_preserve_candidates_and_errors(self):
        folder = self.root / "run"
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"source_url": self.url, "status": "discovered", "clips": []}))
        (folder / "shortlist.json").write_text(json.dumps({"candidates": [
            {"id": "a", "question": "Why?", "start": 10, "end": 30},
            {"id": "b", "question": "How?", "start": 40, "end": 65}]}))
        result = self.store.import_run(folder)
        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(self.store.get_video(result["video_id"])["candidate_count"], 2)
        self.assertEqual(self.store.get_video(result["video_id"])["rendered_reel_count"], 0)
        (folder / "run.json").write_text(json.dumps({"source_url": self.url, "status": "failed", "error": "Renderer stopped", "clips": []}))
        failed = self.store.import_run(folder)
        source = self.store.get_video(result["video_id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(source["last_error"], "Renderer stopped")
        self.assertEqual(source["candidate_count"], 2)
        self.assertEqual(len(source["runs"]), 1)

    def test_run_render_counts_and_duplicate_import(self):
        path = self.recipe()
        folder = self.root / "finished-run"
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"source_url": self.url, "status": "completed", "clips": [
            {"id": "qa-001", "recipe_path": str(path), "video_path": str(path.parent / "reel.mp4")}]}))
        result = self.store.import_run(folder)
        repeated = self.store.import_run(folder)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["imported_versions"], 1)
        self.assertEqual(repeated["imported_versions"], 0)
        self.assertEqual(self.store.get_video(result["video_id"])["rendered_reel_count"], 1)

    def test_historical_revision_run_can_get_source_from_its_recipe(self):
        path = self.recipe()
        folder = self.root / "revision-run"
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"status": "completed", "mode": "revision", "clips": [
            {"id": "qa-001", "recipe_path": str(path), "video_path": str(path.parent / "reel.mp4") }]}))
        result = self.store.import_run(folder)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.store.get_video(result["video_id"])["youtube_id"], "jgQH_kplVsc")

    def test_exact_runs_do_not_inflate_discovery_candidate_count(self):
        for name, mode, size in (("discovery", "discovery", 12), ("exact-one", "exact", 1), ("exact-two", "exact", 1)):
            folder = self.root / name
            folder.mkdir()
            (folder / "run.json").write_text(json.dumps({"source_url": self.url, "mode": mode, "status": "discovered", "clips": [],
                "candidates": [{"id": str(i), "question": "Why?", "start": i * 30, "end": i * 30 + 20} for i in range(size)]}))
            self.store.import_run(folder)
        video = self.store.list_videos()[0]
        self.assertEqual(video["candidate_count"], 12)
        self.assertEqual(video["candidate_occurrence_count"], 14)

    def test_missing_render_is_blocked_and_does_not_count_a_reel(self):
        path = self.recipe()
        (path.parent / "reel.mp4").unlink()
        with self.assertRaises(LibraryError):
            self.store.import_recipe(path)
        video = self.store.list_videos()[0]
        self.assertEqual(video["status"], "blocked")
        self.assertEqual(video["rendered_reel_count"], 0)
        self.assertIn("existing local MP4", video["last_error"])

    def test_shared_links_support_multiple_providers_without_publishing(self):
        identifier = self.store.import_recipe(self.recipe())["reel_id"]
        first = self.store.add_shared_link(identifier, "https://drive.google.com/file/d/example", "drive", "Review copy")
        self.store.add_shared_link(identifier, "https://www.instagram.com/reel/example/", "instagram")
        repeated = self.store.add_shared_link(identifier, first["url"], "drive", "Updated label")
        self.assertEqual(first["id"], repeated["id"])
        self.assertEqual(len(self.store.get_reel(identifier)["shared_links"]), 2)
        self.assertEqual(self.store.get_reel(identifier)["status"], "draft")
        updated = self.store.update_shared_link(first["id"], url="https://example.com/new", label="New copy")
        self.assertEqual(updated["label"], "New copy")
        self.assertEqual(LibraryStore(self.db).get_reel(identifier)["shared_links"][0]["url"], updated["url"])

    def test_link_urls_reject_active_schemes_and_mark_local_urls(self):
        identifier = self.store.import_recipe(self.recipe())["reel_id"]
        for url in ("javascript:alert(1)", "file:///tmp/reel.mp4", "https://user:secret@example.com/x", "not a url"):
            with self.subTest(url=url), self.assertRaises(LibraryError):
                self.store.add_shared_link(identifier, url)
        local = self.store.add_shared_link(identifier, "http://127.0.0.1:8878/api/reels/1/media")
        self.assertTrue(local["is_local_url"])
        self.assertEqual(self.store.get_reel(identifier)["status"], "draft")

    def test_media_requires_registered_path_and_unchanged_hash(self):
        path = self.recipe()
        identifier = self.store.import_recipe(path)["reel_id"]
        self.assertEqual(self.store.media_file(identifier)[0], path.parent / "reel.mp4")
        (path.parent / "reel.mp4").write_bytes(b"changed after registration")
        with self.assertRaisesRegex(LibraryError, "missing or changed"):
            self.store.media_file(identifier)
        with self.assertRaises(LibraryError):
            self.store.media_file(999)

    def test_status_and_local_import_validation(self):
        identifier = self.store.import_recipe(self.recipe())["reel_id"]
        self.assertEqual(self.store.update_reel_status(identifier, "reviewed")["status"], "reviewed")
        with self.assertRaises(LibraryError):
            self.store.update_reel_status(identifier, "invented")
        with self.assertRaises(LibraryError):
            self.store.upsert_video(self.url, status="invented")
        with self.assertRaises(LibraryError):
            self.store.import_run("https://example.com/run.json")

    def test_cyclic_revision_is_rejected_without_counting_a_render(self):
        first = self.recipe("cycle-a", revision_of=str(self.root / "cycle-b" / "recipe.json"))
        self.recipe("cycle-b", payload=b"second", revision_of=str(first))
        with self.assertRaisesRegex(LibraryError, "Cyclic"):
            self.store.import_recipe(first)
        self.assertEqual(self.store.list_videos()[0]["rendered_reel_count"], 0)


if __name__ == "__main__":
    unittest.main()
