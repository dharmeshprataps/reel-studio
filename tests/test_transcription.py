import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from clip_pipeline.pipeline import PipelineError
from clip_pipeline.transcription import _load_model, probe_audio, refine_audio_range, transcribe_audio, transcribe_video, transcript_srt, validate_transcript

try:
    import numpy as np
except ImportError:
    np = None


class TranscriptValidationTests(unittest.TestCase):
    def setUp(self):
        self.transcript = {
            "language": "en", "duration": 10, "model": "base",
            "segments": [{"start": 1.25, "end": 3, "text": " Hello world. ", "words": [
                {"start": 1.25, "end": 2, "word": " Hello"},
                {"start": 2, "end": 3, "word": " world."},
            ]}],
        }

    def test_normalizes_segments_and_keeps_source_offset(self):
        normalized = validate_transcript(self.transcript)
        self.assertEqual(normalized["segments"][0]["id"], 0)
        self.assertEqual(normalized["text"], "Hello world.")
        self.assertIn("00:00:01,250 --> 00:00:03,000", transcript_srt(normalized))

    def test_invalid_nonfinite_or_out_of_bounds_times_rejected(self):
        for start, end in [(float("nan"), 3), (1, float("inf")), (-1, 3), (4, 3), (1, 11), (True, 3)]:
            with self.subTest(start=start, end=end):
                data = copy.deepcopy(self.transcript)
                data["segments"][0].update(start=start, end=end)
                with self.assertRaises(PipelineError):
                    validate_transcript(data)

    def test_sorted_overlapping_segments_are_allowed(self):
        self.transcript["segments"].append({"start": 2.5, "end": 4, "text": "Another speaker."})
        self.assertEqual(len(validate_transcript(self.transcript)["segments"]), 2)
        self.transcript["segments"].reverse()
        with self.assertRaises(PipelineError):
            validate_transcript(self.transcript)

    def test_imported_segment_times_work_without_words(self):
        del self.transcript["segments"][0]["words"]
        self.assertEqual(validate_transcript(self.transcript)["segments"][0]["words"], [])

    def test_words_outside_segment_are_rejected(self):
        self.transcript["segments"][0]["words"][0]["start"] = 0
        with self.assertRaises(PipelineError):
            validate_transcript(self.transcript)

    def test_small_end_drift_is_clamped_and_empty_speech_rejected(self):
        data = {"segments": [{"start": 9, "end": 10.05, "text": "The end."}]}
        self.assertEqual(validate_transcript(data, duration=10)["segments"][0]["end"], 10)
        for segments in [[], [{"start": 0, "end": 1, "text": "  "}]]:
            with self.subTest(segments=segments), self.assertRaises(PipelineError):
                validate_transcript({"segments": segments}, duration=10)

    def test_confidence_and_word_probability_are_preserved_and_validated(self):
        segment = self.transcript["segments"][0]
        segment.update(avg_logprob=-0.25, no_speech_prob=0.01, compression_ratio=1.4)
        segment["words"][0]["probability"] = 0.91
        result = validate_transcript(self.transcript)
        self.assertEqual(result["segments"][0]["avg_logprob"], -0.25)
        self.assertEqual(result["segments"][0]["words"][0]["probability"], 0.91)
        segment["no_speech_prob"] = 1.1
        with self.assertRaises(PipelineError):
            validate_transcript(self.transcript)

    def test_probe_audio_accepts_audio_only_container_duration(self):
        metadata = {"streams": [{"codec_type": "audio", "duration": "N/A"}], "format": {"duration": "12.5"}}
        with patch("clip_pipeline.transcription._run", return_value=json.dumps(metadata)):
            self.assertEqual(probe_audio("audio.webm"), {"duration": 12.5, "has_audio": True})


class TranscriptionStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root / "video.mp4"
        self.video.touch()

    def test_model_called_with_real_word_timing_and_files_saved(self):
        word = SimpleNamespace(start=1, end=2, word=" Hello.")
        segment = SimpleNamespace(start=1, end=2, text=" Hello.", words=[word])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        output = self.root / "transcript"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10) as extract, patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            result = transcribe_video(self.video, output, model="base")
        extract.assert_called_once_with(self.video.resolve(), output / "audio.wav")
        recognizer.transcribe.assert_called_once_with(str(output / "audio.wav"), language=None, beam_size=5, vad_filter=True,
                                                      word_timestamps=True, condition_on_previous_text=True)
        self.assertEqual(json.loads((output / "transcript.json").read_text()), result)
        self.assertIn("00:00:01,000 --> 00:00:02,000", (output / "transcript.srt").read_text())

    def test_model_failure_does_not_create_successful_transcript(self):
        output = self.root / "transcript"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", side_effect=RuntimeError("model unavailable")):
            with self.assertRaisesRegex(PipelineError, "model unavailable"):
                transcribe_video(self.video, output)
        self.assertFalse((output / "transcript.json").exists())

    @unittest.skipIf(np is None, "NumPy is installed with the optional transcription dependencies")
    def test_provider_numpy_times_convert_to_json_numbers(self):
        word = SimpleNamespace(start=np.float32(1), end=np.float64(2), word=" Hello.")
        segment = SimpleNamespace(start=np.float64(1), end=np.float32(2), text=" Hello.", words=[word])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        output = self.root / "transcript"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            transcript = transcribe_video(self.video, output)
        self.assertIs(type(transcript["segments"][0]["start"]), float)
        self.assertIs(type(transcript["segments"][0]["words"][0]["end"]), float)
        diagnostic = json.loads((output / "transcript.raw.json").read_text())
        self.assertEqual(diagnostic["status"], "unvalidated_diagnostic")

    def test_normalization_failure_retains_complete_diagnostic_asr(self):
        segment = SimpleNamespace(start=1, end=20, text=" Outside source.", words=[])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        output = self.root / "transcript"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            with self.assertRaisesRegex(PipelineError, "exceeds source duration"):
                transcribe_video(self.video, output)
        diagnostic = json.loads((output / "transcript.raw.json").read_text())
        self.assertEqual(diagnostic["segments"][0]["end"], 20)
        self.assertEqual(diagnostic["status"], "unvalidated_diagnostic")
        self.assertFalse((output / "transcript.json").exists())

    def test_explicit_device_options_are_forwarded_and_saved(self):
        segment = SimpleNamespace(start=1, end=2, text=" Hello.", words=[])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        output = self.root / "transcript"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer) as load:
            transcript = transcribe_video(self.video, output, model="small", device="mps", compute_type="float16")
        load.assert_called_once_with("small", device="mps", compute_type="float16")
        self.assertEqual(transcript["device"], "mps")
        self.assertEqual(transcript["compute_type"], "float16")
        self.assertEqual(json.loads((output / "transcript.raw.json").read_text())["device"], "mps")

    def test_unsupported_device_fails_before_extracting(self):
        with patch("clip_pipeline.transcription._extract_audio") as extract:
            with self.assertRaisesRegex(PipelineError, "device must be"):
                transcribe_video(self.video, self.root / "transcript", device="cuda")
            extract.assert_not_called()

    def test_existing_output_not_overwritten(self):
        output = self.root / "transcript"
        output.mkdir()
        sentinel = output / "transcript.json"
        sentinel.write_text("keep")
        with patch("clip_pipeline.transcription._extract_audio") as extract:
            with self.assertRaises(PipelineError):
                transcribe_video(self.video, output)
            extract.assert_not_called()
        self.assertEqual(sentinel.read_text(), "keep")

    def test_audio_only_recognition_preserves_confidence_and_reports_progress(self):
        records = [SimpleNamespace(start=float(i * 2), end=float(i * 2 + 1), text=f" Sentence {i}.", words=[],
                                   avg_logprob=-0.3, no_speech_prob=0.02, compression_ratio=1.2) for i in range(40)]
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter(records), SimpleNamespace(language="en", duration=100, duration_after_vad=80,
                                                                          language_probability=0.96))
        updates = []
        output = self.root / "audio-transcript"
        with patch("clip_pipeline.transcription._extract_audio_file", return_value=100) as extract, patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            result = transcribe_audio(self.video, output, source_duration=100, progress=updates.append)
        extract.assert_called_once_with(self.video.resolve(), output / "audio.wav", source_duration=100)
        self.assertEqual(result["model"], "small")
        self.assertEqual(result["recognition_metadata"]["language_probability"], 0.96)
        self.assertEqual(result["segments"][0]["no_speech_prob"], 0.02)
        self.assertEqual(updates, [{"source_seconds": 79.0, "source_duration": 100, "segment_count": 40}])

    def test_refinement_offsets_segments_words_to_source_clock_and_retains_relative_provenance(self):
        relative = {"schema_version": 1, "duration": 20, "language": "en", "model": "medium", "device": "mps", "compute_type": "float16",
                    "segments": [{"id": 0, "start": 1, "end": 4, "text": "Hello again.", "avg_logprob": -0.2,
                                  "words": [{"start": 1, "end": 2, "word": "Hello"}, {"start": 2, "end": 4, "word": " again."}]}]}
        output = self.root / "refinement"
        with patch("clip_pipeline.transcription._run"), patch("clip_pipeline.transcription.transcribe_audio", return_value=relative) as transcribe:
            result = refine_audio_range(self.video, output, start=100, end=120, source_duration=200)
        self.assertEqual(result["segments"][0]["start"], 101)
        self.assertEqual(result["segments"][0]["words"][1]["end"], 104)
        self.assertEqual(result["duration"], 200)
        self.assertEqual(result["segments"][0]["avg_logprob"], -0.2)
        self.assertEqual(result["refinement_range"], {"start": 100, "end": 120})
        self.assertIn("recognition", result["provenance"]["relative_transcript_path"])
        self.assertEqual(relative["segments"][0]["start"], 1)
        self.assertEqual(transcribe.call_args.kwargs["source_duration"], 20)
        self.assertIn("00:01:41,000 --> 00:01:44,000", (output / "transcript.srt").read_text())

    def test_refinement_rejects_invalid_ranges_before_creating_outputs(self):
        output = self.root / "refinement"
        with self.assertRaises(PipelineError):
            refine_audio_range(self.video, output, start=100, end=250, source_duration=200)
        self.assertFalse(output.exists())

    def test_recognizer_instance_is_reused_with_bounded_cache(self):
        import sys
        constructor = Mock(side_effect=[object(), object()])
        modules = {"faster_whisper": SimpleNamespace(WhisperModel=constructor),
                   "ctranslate2": SimpleNamespace(get_supported_compute_types=lambda device: {"int8", "float16"})}
        _load_model.cache_clear()
        try:
            with patch.dict(sys.modules, modules):
                first = _load_model("small", "cpu", "int8")
                self.assertIs(first, _load_model("small", "cpu", "int8"))
                _load_model("medium", "mps", "float16")
            self.assertEqual(constructor.call_count, 2)
            self.assertEqual(_load_model.cache_info().currsize, 1)
        finally:
            _load_model.cache_clear()

    def test_explicit_decode_profile_is_forwarded_and_preserved(self):
        segment = SimpleNamespace(start=1, end=2, text=" Hello.", words=[])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="hi"))
        output = self.root / "profile"
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            result = transcribe_video(self.video, output, beam_size=1, temperature=0, multilingual=True)
        kwargs = recognizer.transcribe.call_args.kwargs
        self.assertEqual(kwargs["beam_size"], 1)
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertTrue(kwargs["multilingual"])
        self.assertEqual(result["language"], "mixed")
        self.assertEqual(result["decoding_profile"], {"beam_size": 1, "temperature": 0.0, "multilingual": True,
                                                     "initial_language": "hi", "condition_on_previous_text": True})
        self.assertEqual(json.loads((output / "transcript.raw.json").read_text())["language"], "mixed")

    def test_default_profile_keeps_library_temperature_and_monolingual_defaults(self):
        segment = SimpleNamespace(start=1, end=2, text=" Hello.", words=[])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            result = transcribe_video(self.video, self.root / "defaults")
        self.assertNotIn("temperature", recognizer.transcribe.call_args.kwargs)
        self.assertNotIn("multilingual", recognizer.transcribe.call_args.kwargs)
        self.assertEqual(result["decoding_profile"]["temperature"], None)
        self.assertEqual(result["decoding_profile"]["beam_size"], 5)
        self.assertEqual(result["language"], "en")

    def test_invalid_decode_profiles_fail_before_extracting(self):
        for options in [{"beam_size": 0}, {"beam_size": True}, {"temperature": float("nan")}, {"temperature": 2}, {"multilingual": "yes"}]:
            with self.subTest(options=options), patch("clip_pipeline.transcription._extract_audio") as extract:
                with self.assertRaises(PipelineError):
                    transcribe_video(self.video, self.root / "invalid", **options)
                extract.assert_not_called()

    def test_refinement_forwards_decode_settings(self):
        relative = {"duration": 20, "language": "en", "model": "medium", "segments": [{"start": 1, "end": 2, "text": "Word.", "words": []}]}
        with patch("clip_pipeline.transcription._run"), patch("clip_pipeline.transcription.transcribe_audio", return_value=relative) as recognize:
            refine_audio_range(self.video, self.root / "refine-profile", start=100, end=120, source_duration=200,
                               beam_size=2, temperature=0, multilingual=True)
        self.assertEqual(recognize.call_args.kwargs["beam_size"], 2)
        self.assertEqual(recognize.call_args.kwargs["temperature"], 0)
        self.assertTrue(recognize.call_args.kwargs["multilingual"])

    def test_previous_text_conditioning_can_be_disabled_and_is_recorded(self):
        segment = SimpleNamespace(start=1, end=2, text="Independent English sentence.", words=[])
        recognizer = Mock()
        recognizer.transcribe.return_value = (iter([segment]), SimpleNamespace(language="en"))
        with patch("clip_pipeline.transcription._extract_audio", return_value=10), patch("clip_pipeline.transcription._load_model", return_value=recognizer):
            result = transcribe_video(self.video, self.root / "no-conditioning", language="en",
                                      condition_on_previous_text=False)
        self.assertFalse(recognizer.transcribe.call_args.kwargs["condition_on_previous_text"])
        self.assertFalse(result["decoding_profile"]["condition_on_previous_text"])
        self.assertEqual(validate_transcript(result)["decoding_profile"]["condition_on_previous_text"], False)

    def test_invalid_previous_text_conditioning_is_rejected_before_extraction(self):
        with patch("clip_pipeline.transcription._extract_audio") as extract:
            with self.assertRaises(PipelineError):
                transcribe_video(self.video, self.root / "invalid-conditioning", condition_on_previous_text="false")
        extract.assert_not_called()


if __name__ == "__main__":
    unittest.main()
