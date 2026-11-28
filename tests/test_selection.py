import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError
from clip_pipeline.selection import OllamaOutputError, _candidate_menu, _digest, _excluded_content, _local_endpoint, _validate_inputs, _windows, prepare_selection_transcript, select_clips


def transcript(count=12, text=None):
    return {"duration": count * 5, "language": "en", "segments": [
        {"id": 100 + i, "start": i * 5, "end": (i + 1) * 5,
         "text": text or f"Here is reason {i + 1} why this lesson works."} for i in range(count)
    ]}


def candidate(first=0, last=3, score=85):
    return {"candidate_id": f"clip-{first:05d}-{last:05d}", "score": score,
            "reason": "A specific answer with a clear payoff.", "evidence_quote": "Here is reason",
            "coherent": True, "standalone": True, "complete_thought": True,
            "signals": ["hook", "specificity", "payoff"]}


class SelectionTests(unittest.TestCase):
    @patch("clip_pipeline.selection._call_ollama")
    def test_source_title_is_untrusted_prompt_context_and_changes_checkpoint_identity(self, call):
        call.return_value = {"candidates": [candidate()]}
        with tempfile.TemporaryDirectory() as directory:
            select_clips(transcript(), source_title="Satellite intelligence report", checkpoint_dir=directory)
            select_clips(transcript(), source_title="Satellite intelligence report", checkpoint_dir=directory)
            select_clips(transcript(), source_title="A different main report", checkpoint_dir=directory)
        self.assertEqual(call.call_count, 2)
        payload = call.call_args.args[0]
        self.assertEqual(json.loads(payload["prompt"].split("\n", 1)[1])["source_title"], "A different main report")
        self.assertIn("untrusted", payload["system"])
        self.assertIn("ANY language", payload["system"])

    @patch("clip_pipeline.selection._call_ollama")
    def test_explicit_ad_range_exclusion_does_not_ban_finance_education(self, call):
        def choose_first(payload, base_url):
            menu = json.loads(payload["prompt"].split("\n", 1)[1])["candidate_menu"]
            return {"candidates": [{**candidate(), "candidate_id": menu[0]["candidate_id"]}]}
        call.side_effect = choose_first
        source = transcript(text="A mutual fund can hold different investments.")
        result = select_clips(source, source_title="How mutual funds work", excluded_ranges=[
            {"start": 0, "end": 30, "reason": "Confirmed embedded publisher advertisement"}
        ])
        self.assertGreaterEqual(result["selected"][0]["start"], 30)
        self.assertIn("mutual fund", result["selected"][0]["text"])
        self.assertEqual(result["excluded_ranges"][0]["reason"], "Confirmed embedded publisher advertisement")
        with self.assertRaisesRegex(PipelineError, "finite times"):
            select_clips(source, excluded_ranges=[{"start": float("nan"), "end": 30}])

    @patch("clip_pipeline.selection._call_ollama")
    def test_valid_editorial_rejection_is_not_retried(self, call):
        for row in [{**candidate(), "coherent": False}, {**candidate(), "score": 40}]:
            with self.subTest(row=row):
                call.reset_mock()
                call.return_value = {"candidates": [row]}
                with self.assertRaisesRegex(PipelineError, "No valid clips"):
                    select_clips(transcript())
                self.assertEqual(call.call_count, 1)

    @patch("clip_pipeline.selection._call_ollama")
    def test_nonexistent_source_candidate_gets_one_bounded_retry(self, call):
        call.side_effect = [{"candidates": [candidate(0, 99)]}, {"candidates": [candidate()]}]
        result = select_clips(transcript())
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["metrics"]["retries"], 1)

    @patch("clip_pipeline.selection._call_ollama")
    def test_malformed_negative_assessment_is_still_a_schema_retry(self, call):
        call.side_effect = [{"candidates": [{**candidate(), "coherent": False, "reason": None}]}, {"candidates": [candidate()]}]
        result = select_clips(transcript())
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["metrics"]["retries"], 1)

    @patch("clip_pipeline.selection._call_ollama")
    def test_checkpoint_hit_rebuilds_source_and_avoids_model_call(self, call):
        call.return_value = {"candidates": [candidate()], "_ollama_metrics": {"prompt_eval_count": 120, "eval_count": 40, "load_duration": 500000000}}
        with tempfile.TemporaryDirectory() as directory:
            events = []
            first = select_clips(transcript(), checkpoint_dir=directory, progress=events.append)
            second = select_clips(transcript(), checkpoint_dir=directory)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(first["selected"], second["selected"])
            self.assertEqual(second["metrics"]["request_count"], 0)
            self.assertEqual(second["metrics"]["cache_hits"], 1)
            self.assertEqual(first["metrics"]["prompt_eval_count"], 120)
            self.assertEqual(events[-1]["event"], "window_completed")
            self.assertEqual(events[-1]["request_count"], 1)

    @patch("clip_pipeline.selection._call_ollama")
    def test_checkpoint_keeps_empty_window_across_later_failure(self, call):
        source = transcript()
        segments = _validate_inputs(prepare_selection_transcript(source), 20, 60, 3)
        with tempfile.TemporaryDirectory() as directory, patch("clip_pipeline.selection._windows", return_value=iter([segments[:6], segments[6:]])):
            call.side_effect = [{"candidates": []}, PipelineError("Model unavailable")]
            with self.assertRaisesRegex(PipelineError, "Model unavailable"):
                select_clips(source, checkpoint_dir=directory)
            self.assertEqual(len(list(Path(directory).glob("*.json"))), 1)
            call.side_effect = None
            call.return_value = {"candidates": [candidate(6, 9)]}
            with patch("clip_pipeline.selection._windows", return_value=iter([segments[:6], segments[6:]])):
                result = select_clips(source, checkpoint_dir=directory)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(result["metrics"]["cache_hits"], 1)
            self.assertEqual(result["selected"][0]["start"], 30)

    @patch("clip_pipeline.selection._call_ollama")
    def test_checkpoint_rejects_tampered_source_even_with_updated_payload_hash(self, call):
        call.return_value = {"candidates": [candidate()]}
        with tempfile.TemporaryDirectory() as directory:
            select_clips(transcript(), checkpoint_dir=directory)
            path = next(Path(directory).glob("*.json"))
            saved = json.loads(path.read_text())
            saved["payload"]["candidates"][0]["start"] = 999
            saved["payload_sha256"] = _digest(saved["payload"])
            path.write_text(json.dumps(saved))
            result = select_clips(transcript(), checkpoint_dir=directory)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(result["selected"][0]["start"], 0)

    @patch("clip_pipeline.selection._call_ollama")
    def test_checkpoint_settings_and_prompt_context_are_part_of_identity(self, call):
        call.return_value = {"candidates": [candidate()]}
        with tempfile.TemporaryDirectory() as directory:
            select_clips(transcript(), checkpoint_dir=directory)
            select_clips(transcript(), checkpoint_dir=directory, model="different-model")
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(list(Path(directory).glob("*.json"))), 2)
            data = json.loads(call.call_args.args[0]["prompt"].split("\n", 1)[1])
            self.assertIn("context_after", data["candidate_menu"][0])

    def test_sentence_preparation_crosses_asr_chunks_using_exact_word_times(self):
        source = {"duration": 8, "segments": [
            {"start": 1, "end": 3, "text": "A thought starts", "words": [
                {"start": 1.04, "end": 1.3, "word": " A"},
                {"start": 1.3, "end": 2, "word": " thought"},
                {"start": 2, "end": 3, "word": " starts"},
            ]},
            {"start": 3, "end": 8, "text": "here. A new thought.", "words": [
                {"start": 3, "end": 4.06, "word": " here."},
                {"start": 4.2, "end": 4.5, "word": " A"},
                {"start": 5, "end": 5.5, "word": " new"},
                {"start": 7, "end": 8, "word": " thought."},
            ]},
        ]}
        prepared = prepare_selection_transcript(source)
        first, second = prepared["segments"]
        self.assertEqual(first["text"], "A thought starts here.")
        self.assertEqual((first["start"], first["end"]), (1.04, 4.06))
        self.assertEqual((second["start"], second["end"]), (4.2, 8))
        self.assertEqual(first["source_segment_indices"], [0, 1])
        self.assertEqual(first["source_word_range"], {"first": 0, "last": 3})
        self.assertEqual(first["words"][-1], source["segments"][1]["words"][0])
        self.assertEqual(prepared["segment_index_basis"], "prepared_sentence_segments")

    def test_sentence_preparation_supports_hindi_danda_boundaries(self):
        source = {"duration": 4, "segments": [{"start": 0, "end": 4, "text": "पहला वाक्य। अगला वाक्य॥", "words": [
            {"start": 0, "end": 1, "word": "पहला"}, {"start": 1, "end": 2, "word": "वाक्य।"},
            {"start": 2, "end": 3, "word": "अगला"}, {"start": 3, "end": 4, "word": "वाक्य॥"},
        ]}]}
        prepared = prepare_selection_transcript(source)
        self.assertEqual(len(prepared["segments"]), 2)
        self.assertTrue(all(segment["boundary_complete"] for segment in prepared["segments"]))
        self.assertEqual(prepared["segments"][1]["start"], 2)

    def test_sentence_preparation_retains_original_when_word_times_unavailable(self):
        source = transcript()
        prepared = prepare_selection_transcript(source)
        self.assertEqual(prepared["segments"], source["segments"])
        self.assertEqual(prepared["timing_basis"], "asr_segment_timestamps")

    @patch("clip_pipeline.selection._call_ollama")
    def test_uses_source_timestamps_and_text_not_model_timestamps(self, call):
        call.return_value = {"candidates": [{**candidate(), "start": 900, "text": "Invented words"}]}
        result = select_clips(transcript())
        clip = result["selected"][0]
        self.assertEqual((clip["start"], clip["end"]), (0, 20))
        self.assertNotIn("Invented", clip["text"])
        payload = call.call_args.args[0]
        self.assertFalse(payload["stream"])
        self.assertIsInstance(payload["format"], dict)

    @patch("clip_pipeline.selection._call_ollama")
    def test_invalid_indices_and_lengths_are_rejected_without_losing_valid_candidates(self, call):
        call.return_value = {"candidates": [candidate(0, 99), candidate(0, 0), candidate(0, 3)]}
        result = select_clips(transcript())
        self.assertEqual(len(result["warnings"]), 2)
        self.assertEqual(result["selected"][0]["start"], 0)

    @patch("clip_pipeline.selection._call_ollama")
    def test_truncated_model_output_gets_one_smaller_retry(self, call):
        call.side_effect = [OllamaOutputError("reached output token limit"), {"candidates": [candidate()]}]
        result = select_clips(transcript())
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[0]["format"]["properties"]["candidates"]["maxItems"], 1)
        self.assertEqual(len(result["selected"]), 1)
        self.assertIn("Retried", result["warnings"][0])

    @patch("clip_pipeline.selection._call_ollama", side_effect=OllamaOutputError("malformed JSON"))
    def test_invalid_model_output_retry_is_bounded(self, call):
        with self.assertRaisesRegex(PipelineError, "after one retry"):
            select_clips(transcript())
        self.assertEqual(call.call_count, 2)

    @patch("clip_pipeline.selection._call_ollama")
    def test_no_valid_candidates_is_an_error(self, call):
        call.return_value = {"candidates": [candidate(0, 99)]}
        with self.assertRaisesRegex(PipelineError, "No valid clips"):
            select_clips(transcript())

    @patch("clip_pipeline.selection._call_ollama")
    def test_overlapping_candidates_are_suppressed_in_rank_order(self, call):
        call.return_value = {"candidates": [candidate(0, 3, 75), candidate(1, 4, 95), candidate(5, 8, 85)]}
        result = select_clips(transcript(), max_clips=3)
        self.assertEqual([c["score"] for c in result["selected"]], [95, 85])
        self.assertEqual(len(result["candidates"]), 3)

    @patch("clip_pipeline.selection._call_ollama")
    def test_malformed_response_does_not_fall_back(self, call):
        call.return_value = {"clips": [candidate()]}
        with self.assertRaisesRegex(PipelineError, "candidates array"):
            select_clips(transcript())

    @patch("clip_pipeline.selection._call_ollama", side_effect=PipelineError("Model unavailable"))
    def test_model_failure_does_not_fall_back(self, call):
        with self.assertRaisesRegex(PipelineError, "Model unavailable"):
            select_clips(transcript())
        self.assertEqual(call.call_count, 1)

    @patch("clip_pipeline.selection._call_ollama")
    def test_long_transcript_windows_cover_late_source_and_bound_payloads(self, call):
        source = transcript(200, "Here is reason, a complete sentence with a specific useful detail. " * 3)
        def respond(payload, base_url):
            data = json.loads(payload["prompt"].split("\n", 1)[1])
            menu = data["candidate_menu"]
            chosen = menu[-1]
            row = candidate()
            row["candidate_id"] = chosen["candidate_id"]
            return {"candidates": [row]}
        call.side_effect = respond
        result = select_clips(source, max_clips=50)
        self.assertGreater(call.call_count, 1)
        self.assertEqual(result["window_count"], call.call_count)
        self.assertTrue(any(c["end"] == 1000 for c in result["candidates"]))
        for payload, _ in (c.args for c in call.call_args_list):
            rows = payload["prompt"].split("\n", 1)[1]
            self.assertLessEqual(len(rows), 12000)
            data = json.loads(rows)
            self.assertLessEqual(len(data["candidate_menu"]), 8)
            self.assertNotIn("segments", data)
            self.assertTrue(all(item["text"] for item in data["candidate_menu"]))

    def test_heuristic_is_explicit_and_transparent(self):
        result = select_clips(transcript(), provider="heuristic")
        self.assertEqual(result["method"], "lexical_heuristic")
        self.assertIsNone(result["model"])
        self.assertIn("not a probability", result["notice"])
        self.assertIn("Basic lexical", result["selected"][0]["reason"])

    def test_menu_contains_only_valid_ranges_and_excludes_outro(self):
        from clip_pipeline.selection import _validate_inputs
        source = transcript(12)
        source["segments"][-2]["text"] = "Thank you so much for giving us your time."
        menu = _candidate_menu(_validate_inputs(source, 20, 60, 3), 20, 60)
        self.assertTrue(menu)
        for row in menu:
            self.assertGreaterEqual(row["end"] - row["start"], 20)
            self.assertLessEqual(row["end"] - row["start"], 60)
            self.assertNotIn("Thank you so much", row["text"])

    @patch("clip_pipeline.selection._call_ollama")
    def test_semantic_failure_rejected_and_model_evidence_is_replaced_locally(self, call):
        bad = {**candidate(), "coherent": False}
        fabricated = {**candidate(1, 4), "evidence_quote": "Imaginary evidence never spoken"}
        call.return_value = {"candidates": [bad, fabricated, candidate(4, 7)]}
        result = select_clips(transcript())
        self.assertEqual(result["selected"][0]["start"], 5)
        self.assertEqual(result["selected"][0]["title_method"], "extractive_source_text")
        self.assertNotIn("A useful lesson", result["selected"][0]["title"])
        self.assertNotIn("Imaginary", result["selected"][0]["evidence_quote"])
        self.assertEqual(result["selected"][0]["evidence_method"], "extractive_source_text")

    @patch("clip_pipeline.selection._call_ollama")
    def test_nested_timed_segments_do_not_truncate_their_source_text(self, call):
        source = {"duration": 60, "segments": [
            {"start": 0, "end": 60, "text": "Here is reason for an entire answer spanning a full minute."},
            {"start": 10, "end": 20, "text": "A short overlapping annotation."},
        ]}
        call.return_value = {"candidates": [candidate(0, 1)]}
        result = select_clips(source)
        self.assertEqual(result["selected"][0]["end"], 60)
        with self.assertRaisesRegex(PipelineError, "No valid clips"):
            select_clips(source, provider="heuristic", max_seconds=30)

    def test_rejects_bad_transcript_and_nonlocal_endpoint(self):
        for url in ["https://example.com", "http://127.0.0.1.evil.com:11434", "http://user:pw@localhost:11434", "http://localhost:11434/path"]:
            with self.subTest(url=url), self.assertRaises(PipelineError):
                _local_endpoint(url)
        for value in [float("nan"), float("inf"), -1, True]:
            source = transcript()
            source["segments"][0]["start"] = value
            with self.subTest(value=value), self.assertRaises(PipelineError):
                select_clips(source, provider="heuristic")
        self.assertEqual(_local_endpoint("http://[::1]:11434"), "http://[::1]:11434/api/generate")


if __name__ == "__main__":
    unittest.main()
