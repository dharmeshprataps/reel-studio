import unittest

from clip_pipeline.alignment import align_refined_range


def transcript(words, duration=100):
    return {"duration": duration, "segments": [{"words": words}]}


def word(text, start, end):
    return {"word": text, "start": start, "end": end}


class RefinedBoundaryTests(unittest.TestCase):
    def test_previous_fragment_removed_and_exact_closing_time_used(self):
        clip = {"start": 10, "end": 32, "proposal_text": "Number eight all air bases. More than we realize."}
        data = transcript([word(" hide.", 9.9, 10.2), word(" Number", 10.5, 10.6), word(" eight,", 10.6, 11),
            word(" all", 11, 11.2), word(" air", 11.2, 11.4), word(" bases.", 11.4, 12),
            word(" More", 30, 30.5), word(" than", 30.5, 31), word(" we", 31, 31.5), word(" realize.", 31.5, 32.3)])
        aligned = align_refined_range(clip, data, 20, 60)
        self.assertEqual(aligned["start"], 10.5)
        self.assertEqual(aligned["end"], 32.3)
        self.assertEqual(aligned["refined_word_indices"], {"first": 1, "last": 9})
        self.assertEqual(aligned["proposal_range"], {"start": 10, "end": 32})
        self.assertEqual(clip["start"], 10)

    def test_no_matching_words_keeps_original_range(self):
        clip = {"start": 10, "end": 35, "text": "A completely different opening and ending."}
        result = align_refined_range(clip, transcript([word("unrelated", 11, 12)]), 20, 60)
        self.assertEqual((result["start"], result["end"]), (10, 35))
        self.assertEqual(result["boundary_adjustment"]["status"], "retained_no_reliable_anchor")

    def test_adjustment_cannot_violate_length_bounds(self):
        clip = {"start": 10, "end": 30, "text": "Number eight all air bases. More than we realize."}
        data = transcript([word("Number", 11, 11.1), word("eight", 11.1, 11.2), word("all", 11.2, 11.3),
            word("air", 11.3, 11.4), word("More", 28, 28.2), word("than", 28.2, 28.4), word("we", 28.4, 28.6), word("realize", 28.6, 29)])
        result = align_refined_range(clip, data, 20, 60)
        self.assertEqual((result["start"], result["end"]), (10, 30))

    def test_far_away_advertisement_cannot_supply_boundary_anchor(self):
        clip = {"start": 50, "end": 75, "text": "Number eight all air bases. More than we realize."}
        data = transcript([word("Number", 0, 1), word("eight", 1, 2), word("all", 2, 3), word("air", 3, 4), word("realize", 5, 6)])
        result = align_refined_range(clip, data, 20, 60)
        self.assertEqual((result["start"], result["end"]), (50, 75))

    def test_anchor_crosses_asr_segment_boundaries(self):
        clip = {"start": 10, "end": 35, "text": "Number eight all air bases. Clear ending."}
        data = {"duration": 100, "segments": [
            {"words": [word("Number", 10.5, 10.7), word("eight", 10.7, 11)]},
            {"words": [word("all", 11, 11.2), word("air", 11.2, 11.4), word("bases", 11.4, 12),
                       word("Clear", 34, 34.4), word("ending", 34.4, 35.4)]},
        ]}
        result = align_refined_range(clip, data, 20, 60)
        self.assertEqual(result["start"], 10.5)
        self.assertEqual(result["end"], 35.4)

    def test_short_common_single_word_is_not_an_anchor(self):
        clip = {"start": 10, "end": 35, "text": "The missing text is not here."}
        result = align_refined_range(clip, transcript([word("The", 10.3, 10.6), word("here", 34.8, 35.2)]), 20, 60)
        self.assertEqual((result["start"], result["end"]), (10, 35))

    def test_distinctive_word_is_unique_near_boundary_despite_distant_repeat(self):
        clip = {"start": 10, "end": 35, "text": "A missing opening. Yes Shikhar absolutely."}
        data = transcript([word("absolutely", 5, 5.4), word("Yes", 34, 34.2),
                           word("Shekhar", 34.2, 34.7), word("absolutely", 34.7, 35.3)])
        result = align_refined_range(clip, data, 20, 60)
        self.assertEqual(result["end"], 35.3)

    def test_repeated_word_near_boundary_remains_ambiguous(self):
        clip = {"start": 10, "end": 35, "text": "A missing opening. Yes Shikhar absolutely."}
        data = transcript([word("absolutely", 33.5, 34), word("absolutely", 35, 35.3)])
        result = align_refined_range(clip, data, 20, 60)
        self.assertEqual(result["end"], 35)


if __name__ == "__main__":
    unittest.main()
