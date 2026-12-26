import unittest

import video_score as score


class SpeechTest(unittest.TestCase):
    def test_word_errors(self):
        self.assertEqual(score.word_errors("Jó napot, kívánok!", "jó napot kívánok"), (0, 3))
        self.assertEqual(score.word_errors("a fehér furgon megállt", "a fehér furgon"), (1, 4))
        self.assertEqual(score.word_errors("megállt a ház előtt", "megált a ház ott előtt"), (2, 4))

    def test_accents_count_and_silence_must_stay_empty(self):
        self.assertEqual(score.word_errors("öt kör", "ot kor"), (2, 2))
        self.assertEqual(score.word_errors("", "Köszönöm a figyelmet"), (3, 0))


class SearchTest(unittest.TestCase):
    def test_neighbouring_hits_are_one_result_at_the_best_moment(self):
        hits = [("a", 10, 0.2), ("a", 12, 0.9), ("a", 40, 0.5), ("b", 11, 0.7)]
        self.assertEqual(score.merge_hits(hits, 5), [
            ("a", 10, 12, 0.9, 12), ("b", 11, 11, 0.7, 11), ("a", 40, 40, 0.5, 40)])

    def test_rank_needs_the_right_video_and_moment(self):
        results = score.merge_hits([("a", 10, 0.9), ("b", 30, 0.8), ("b", 90, 0.7)], 5)
        self.assertEqual(score.first_rank(results, [("b", 33, 35)], 5), 2)
        self.assertEqual(score.first_rank(results, [("b", 80, 84)], 5), None)
        self.assertEqual(score.first_rank(results, [("c", 10, 10)], 5), None)

    def test_summary(self):
        self.assertEqual(score.summarize([1, 6, None, 5]), {"queries": 4, "hits": 2, "rate": 0.5})
        self.assertEqual(score.summarize([])["rate"], None)

    def test_separation(self):
        self.assertEqual(score.separation([0.9, 0.8], [0.1]), 1.0)
        self.assertEqual(score.separation([0.5], [0.5]), 0.5)
        self.assertEqual(score.separation([], [0.5]), None)


if __name__ == "__main__":
    unittest.main()
