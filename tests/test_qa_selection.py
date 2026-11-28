import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clip_pipeline.pipeline import PipelineError
from clip_pipeline.qa_selection import _build_pairs, _join_words, _pair_prompt, _prepare_units, select_qa_moments


class QASelectionTests(unittest.TestCase):
    def transcript(self, *, timed=True, marked=True):
        segments = []
        for start, text in ((0, 'Is it certain?'), (3, 'No, we are not sure. The plan will work only if funding continues.'), (20, 'What is the next question?')):
            tokens = text.split()
            segment = {'start': start, 'end': start + len(tokens), 'text': ('>> ' if marked else '') + text}
            if timed:
                segment['words'] = [{'start': start + i, 'end': start + i + 1, 'word': w} for i, w in enumerate(tokens)]
            segments.append(segment)
        return {'duration': 40, 'segments': segments}

    def response(self, payload, **changes):
        props = payload['format']['properties']['moments']['items']['properties']
        row = {'pair_id': props['pair_id']['enum'][0], 'question': 'Will the plan definitely work?',
               'endpoint_id': props['endpoint_id']['enum'][-1], 'qualification_ids': [props['qualification_ids']['items']['enum'][-1]],
               'complete': True, 'score': 88, 'why': 'A direct answer with its essential condition.'}
        row.update(changes)
        return {'moments': [row]}

    def run_result(self, *, transcript=None, changes=None, **options):
        with patch('clip_pipeline.qa_selection._call_ollama', side_effect=lambda payload, base_url: self.response(payload, **(changes or {}))) as call:
            result = select_qa_moments(transcript or self.transcript(), **options)
        return result, call

    def test_source_question_and_direct_opening_are_bound_in_code(self):
        result, call = self.run_result(speaker_name='A guest')
        clip = result['selected'][0]
        self.assertEqual((clip['start'], clip['end']), (3, 16))
        self.assertEqual(clip['text'], 'No, we are not sure. The plan will work only if funding continues.')
        self.assertEqual(clip['source_question']['quote'], 'Is it certain?')
        self.assertEqual(clip['source_question']['end'], 3)
        self.assertEqual(clip['answer_speaker'], 'A guest')
        self.assertTrue(clip['boundary_check_required'])
        self.assertFalse(clip['endpoint_verified_against_audio'])
        self.assertEqual(clip['pairing_basis'], 'source_turn_markers_with_question_punctuation')
        self.assertEqual(call.call_count, 1)
        props = call.call_args.args[0]['format']['properties']['moments']['items']['properties']
        self.assertNotIn('opening', props)
        self.assertNotIn('asked', props)
        self.assertNotIn('start', props)
        self.assertNotIn('closing', props)
        self.assertNotIn('qualifications', props)

    def test_other_pair_and_next_question_cannot_cross_bound_answer(self):
        for changes in ({'pair_id': 'another-pair'}, {'endpoint_id': 'E-NEXT-QUESTION'}, {'endpoint_id': 'E-NOT-IN-SOURCE'}):
            with self.subTest(changes=changes):
                result, _ = self.run_result(changes=changes)
                self.assertFalse(result['selected'])
                self.assertTrue(result['warnings'])

    def test_completion_guard_extends_to_adjacent_condition_and_records_added_id(self):
        result, _ = self.run_result(changes={'endpoint_id': 'E01', 'qualification_ids': []})
        clip = result['selected'][0]
        self.assertEqual(clip['endpoint_id'], 'E02')
        self.assertEqual(clip['end'], 16)
        self.assertEqual(clip['completion_guard']['model_endpoint_id'], 'E01')
        self.assertEqual(clip['completion_guard']['added_qualification_ids'], ['S02'])
        self.assertEqual(clip['qualifications'][0]['quote'], 'The plan will work only if funding continues.')

    def test_arbitrary_future_qualification_id_is_rejected_without_adjacent_trigger(self):
        transcript = self.transcript()
        text = 'No. The plan is complicated. It needs more testing.'
        transcript['segments'][1] = {'start': 3, 'end': 3 + len(text.split()), 'text': '>> ' + text,
            'words': [{'start': 3 + i, 'end': 4 + i, 'word': word} for i, word in enumerate(text.split())]}
        result, _ = self.run_result(transcript=transcript, changes={'endpoint_id': 'E01'})
        self.assertFalse(result['selected'])
        self.assertIn('excluded', result['warnings'][0])

    def test_missing_qualification_incomplete_answer_and_nonquestion_are_rejected(self):
        for changes in ({'qualification_ids': ['S-NOT-IN-SOURCE']}, {'complete': False}, {'qualification_ids': None}, {'question': 'This is a statement'}):
            with self.subTest(changes=changes):
                result, _ = self.run_result(changes=changes)
                self.assertFalse(result['selected'])

    def test_lingering_source_cues_do_not_pollute_answer(self):
        transcript = {'duration': 40, 'segments': [
            {'start': 0, 'end': 8, 'text': '>> Is the plan certain?'},
            {'start': 3, 'end': 12, 'text': '>> No, the plan only works if funding continues.'},
            {'start': 10, 'end': 18, 'text': 'That is the important condition.'},
            {'start': 16, 'end': 25, 'text': '>> What happens next?'}]}
        result, _ = self.run_result(transcript=transcript, changes={})
        clip = result['selected'][0]
        self.assertEqual((clip['start'], clip['end']), (3, 18))
        self.assertEqual(clip['question_answer_timing_overlap_seconds'], 5)
        self.assertTrue(clip['timing_warnings'])
        self.assertEqual(clip['text'], 'No, the plan only works if funding continues. That is the important condition.')
        self.assertEqual(clip['context_before']['text'], 'Is the plan certain?')
        self.assertEqual(clip['context_after']['text'], 'What happens next?')

    def test_acknowledgements_and_guest_rhetorical_questions_stay_in_same_answer(self):
        transcript = {'segments': [
            {'start': 0, 'end': 2, 'text': '>> Is the threat real?'},
            {'start': 2, 'end': 10, 'text': ">> We don't have a choice, do we? We must act."},
            {'start': 10, 'end': 11, 'text': '>> Right.'},
            {'start': 11, 'end': 19, 'text': '>> But is anything being done? A lot is happening.'},
            {'start': 19, 'end': 23, 'text': '>> What should happen next?'}]}
        pairs = _build_pairs(_prepare_units(transcript))
        self.assertEqual(len(pairs), 1)
        self.assertTrue(_join_words(pairs[0]['answer_words']).endswith('A lot is happening.'))
        self.assertNotIn('What should happen next?', _join_words(pairs[0]['answer_words']))

    def test_consecutive_fragment_markers_merge_one_host_question(self):
        transcript = {'segments': [
            {'start': 0, 'end': 2, 'text': '>> to business when it'},
            {'start': 1, 'end': 4, 'text': '>> serves you, but what about Iran?'},
            {'start': 4, 'end': 15, 'text': '>> Oh, absolutely. The evidence matters and it needs careful attention.'}]}
        pair = _build_pairs(_prepare_units(transcript))[0]
        self.assertEqual(pair['question_words'][0]['start'], 0)
        self.assertEqual(_join_words(pair['question_words']), 'to business when it serves you, but what about Iran?')

    def test_no_marker_adjacency_is_explicitly_weak(self):
        result, _ = self.run_result(transcript=self.transcript(timed=False, marked=False))
        self.assertEqual(result['selected'][0]['pairing_basis'], 'punctuated_question_adjacency_inferred_weak')
        self.assertEqual(result['selected'][0]['timing_basis'], 'estimated_from_source_cues')

    def test_full_later_context_visible_but_cannot_be_selected(self):
        pair = _build_pairs(_prepare_units(self.transcript()), 8)[0]
        self.assertTrue(pair['later_words'])
        self.assertIn('only if funding continues.', _pair_prompt(pair, speaker_name=None, source_title=None, max_seconds=8))
        result, _ = self.run_result(max_seconds=8)
        self.assertFalse(result['selected'])
        self.assertIn('cannot fit', result['warnings'][0])

    def test_completion_guard_recurses_through_adjacent_qualifying_sentences(self):
        transcript = {'segments': [{'start': 0, 'end': 3, 'text': '>> Will this work?'},
            {'start': 3, 'end': 24, 'text': '>> No, it works in this setting. But only if funding continues. However the future is uncertain.'}]}
        result, _ = self.run_result(transcript=transcript, changes={'endpoint_id': 'E01', 'qualification_ids': []})
        clip = result['selected'][0]
        self.assertEqual(clip['completion_guard']['final_endpoint_id'], 'E03')
        self.assertEqual(clip['completion_guard']['added_qualification_ids'], ['S02', 'S03'])
        self.assertTrue(clip['text'].endswith('However the future is uncertain.'))

    def test_long_explanatory_appositive_shortens_without_losing_question(self):
        question = "Is Iran becoming China's new Pakistan, a partner who helps keep a rival busy?"
        result, _ = self.run_result(changes={'question': question})
        self.assertEqual(result['selected'][0]['question'], "Is Iran becoming China's new Pakistan?")
        self.assertEqual(result['selected'][0]['original_question'], question)

    def test_long_conditional_appositive_is_not_silently_removed(self):
        question = "Is Iran becoming China's new Pakistan, a partner who might change policy?"
        result, _ = self.run_result(changes={'question': question})
        self.assertFalse(result['selected'])
        self.assertIn('cannot be shortened', result['warnings'][0])

    def test_no_pair_returns_empty_without_call(self):
        with patch('clip_pipeline.qa_selection._call_ollama') as call:
            result = select_qa_moments({'segments': [{'start': 0, 'end': 10, 'text': 'A monologue with no explicit question or speaker changes.'}]})
        call.assert_not_called()
        self.assertEqual(result['status'], 'no_qa_moments')

    def test_oversized_full_context_is_skipped_without_silent_truncation(self):
        transcript = {'segments': [{'start': 0, 'end': 3, 'text': '>> Could this plan fail?'},
            {'start': 3, 'end': 2000, 'text': '>> ' + 'The plan continues. ' * 1000}]}
        with patch('clip_pipeline.qa_selection._call_ollama') as call:
            result = select_qa_moments(transcript)
        call.assert_not_called()
        self.assertFalse(result['selected'])
        self.assertIn('without truncating', result['warnings'][0])
        self.assertTrue(result['metrics']['windows'][0]['skipped'])

    def test_cache_reuses_calls_and_invalidates_model_or_context(self):
        with tempfile.TemporaryDirectory() as temp, patch('clip_pipeline.qa_selection._call_ollama', side_effect=lambda p, u: self.response(p)) as call:
            first = select_qa_moments(self.transcript(), checkpoint_dir=temp)
            second = select_qa_moments(self.transcript(), checkpoint_dir=temp)
            self.assertEqual(first['selected'], second['selected'])
            self.assertEqual(call.call_count, 1)
            self.assertEqual(second['metrics']['request_count'], 0)
            self.assertEqual(second['metrics']['cache_hits'], 1)
            select_qa_moments(self.transcript(), checkpoint_dir=temp, model='another-local-model')
            altered = self.transcript()
            altered['segments'][-1]['text'] = '>> What comes after this?'
            altered['segments'][-1].pop('words')
            select_qa_moments(altered, checkpoint_dir=temp)
            self.assertEqual(call.call_count, 3)

    def test_corrupt_cache_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as temp, patch('clip_pipeline.qa_selection._call_ollama', side_effect=lambda p, u: self.response(p)) as call:
            select_qa_moments(self.transcript(), checkpoint_dir=temp)
            path = next(Path(temp).glob('*.json'))
            saved = json.loads(path.read_text())
            saved['response']['moments'][0]['score'] = 99
            path.write_text(json.dumps(saved))
            select_qa_moments(self.transcript(), checkpoint_dir=temp)
            self.assertEqual(call.call_count, 2)

    def test_malformed_response_has_no_retry_or_invented_fallback(self):
        for response in ({'moments': 'bad'}, [], {'moments': []}):
            with patch('clip_pipeline.qa_selection._call_ollama', return_value=response) as call:
                result = select_qa_moments(self.transcript())
            self.assertEqual(call.call_count, 1)
            self.assertFalse(result['selected'])

    def test_qwen3_disables_thinking_and_uses_no_example_answer(self):
        result, call = self.run_result(model='qwen3:8b')
        self.assertTrue(result['selected'])
        payload = call.call_args.args[0]
        self.assertIs(payload['think'], False)
        self.assertEqual(payload['options']['temperature'], 0)
        self.assertNotIn('FORMAT EXAMPLE', payload['prompt'])

    def test_bad_source_remote_endpoint_and_invalid_budget_fail_before_call(self):
        malformed = self.transcript()
        malformed['segments'][0]['end'] = float('nan')
        with patch('clip_pipeline.qa_selection._call_ollama') as call:
            for transcript, options in ((malformed, {}), (self.transcript(), {'base_url': 'https://example.com'}), (self.transcript(), {'max_seconds': 181})):
                with self.subTest(options=options), self.assertRaises(PipelineError):
                    select_qa_moments(transcript, **options)
            call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
