import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.cache import ArtifactCache, cache_key


class ArtifactCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cache = ArtifactCache(self.root / "cache")
        self.artifact = self.root / "transcript.json"
        self.artifact.write_text('{"text":"original speech"}')
        self.key = cache_key({"audio": "hash", "model": "small", "language": "en"})

    def test_cache_identity_is_order_independent_and_stage_settings_are_independent(self):
        self.assertEqual(cache_key({"b": 2, "a": 1}), cache_key({"a": 1, "b": 2}))
        changed_ranking = cache_key({"transcript": "hash", "prompt_version": 2})
        self.assertNotEqual(changed_ranking, cache_key({"transcript": "hash", "prompt_version": 3}))
        self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
        self.assertEqual(self.cache.get("transcription", self.key), {"path": str(self.artifact)})
        self.assertIsNone(self.cache.get("selection", self.key))
        self.assertEqual((self.cache.hits, self.cache.misses), (1, 1))

    def test_changed_or_missing_artifact_invalidates_entry(self):
        for changed in [True, False]:
            with self.subTest(changed=changed):
                self.artifact.write_text("original speech")
                self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
                if changed:
                    self.artifact.write_text("different speech")
                else:
                    self.artifact.unlink()
                self.assertIsNone(self.cache.get("transcription", self.key))
        self.assertEqual(self.cache.invalid, 2)
        self.assertEqual(self.cache.hits, 0)

    def test_invalid_json_and_wrong_identity_are_cache_misses(self):
        self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
        entry = self.cache.root / "entries" / "transcription" / f"{self.key}.json"
        entry.write_text("partial JSON {")
        self.assertIsNone(self.cache.get("transcription", self.key))
        self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
        record = json.loads(entry.read_text())
        record["key"] = "another identity"
        entry.write_text(json.dumps(record))
        self.assertIsNone(self.cache.get("transcription", self.key))
        self.assertEqual(self.cache.invalid, 2)

    def test_malformed_decoded_entries_are_cache_misses_instead_of_crashes(self):
        self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
        entry = self.cache.root / "entries" / "transcription" / f"{self.key}.json"
        for record in [[], {"schema_version": 1, "key": self.key, "files": []}]:
            with self.subTest(record=record):
                entry.write_text(json.dumps(record))
                self.assertIsNone(self.cache.get("transcription", self.key))

    def test_disabled_cache_does_not_read_or_write_entries(self):
        self.cache.put("transcription", self.key, {"path": str(self.artifact)}, [self.artifact])
        disabled = ArtifactCache(self.cache.root, enabled=False)
        self.assertIsNone(disabled.get("transcription", self.key))
        disabled.put("transcription", "new-key", {"value": "ignored"}, [self.artifact])
        self.assertFalse((disabled.root / "entries" / "transcription" / "new-key.json").exists())
        self.assertEqual(disabled.hits, 0)
        self.assertEqual(disabled.misses, 1)

    def test_versions_and_unique_artifact_allocations_do_not_replace_media(self):
        keys = [self.key, cache_key({"audio": "hash", "model": "medium", "language": "en"})]
        saved = []
        for index, key in enumerate(keys):
            directory = self.cache.allocate("transcription", key)
            self.assertFalse(directory.exists())
            directory.mkdir()
            artifact = directory / "transcript.json"
            artifact.write_text(f"version {index}")
            self.cache.put("transcription", key, {"path": str(artifact)}, [artifact])
            saved.append(artifact)
        self.assertEqual(saved[0].read_text(), "version 0")
        self.assertEqual(saved[1].read_text(), "version 1")
        self.assertNotEqual(self.cache.allocate("transcription", self.key), saved[0].parent)
        for key, path in zip(keys, saved):
            self.assertEqual(self.cache.get("transcription", key)["path"], str(path))

    def test_unfinished_entry_is_never_published(self):
        self.cache.put("transcription", self.key, {"revision": 1}, [self.artifact])
        path = self.cache.root / "entries" / "transcription" / f"{self.key}.json"
        original = path.read_bytes()
        with patch("pathlib.Path.replace", side_effect=OSError("simulated interrupted commit")):
            with self.assertRaisesRegex(OSError, "interrupted commit"):
                self.cache.put("transcription", self.key, {"revision": 2}, [self.artifact])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.cache.get("transcription", self.key), {"revision": 1})

    def test_missing_artifact_cannot_create_a_completed_entry(self):
        missing = self.root / "not-created.json"
        with self.assertRaises(OSError):
            self.cache.put("transcription", self.key, {"path": str(missing)}, [missing])
        self.assertIsNone(self.cache.get("transcription", self.key))
        self.assertFalse((self.cache.root / "entries" / "transcription" / f"{self.key}.json").exists())


if __name__ == "__main__":
    unittest.main()
