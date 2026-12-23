import math
import sys
import types
import unittest
from unittest.mock import patch

import search


A = "a" * 32
B = "b" * 32
C = "c" * 32
VERSION = "v1"


def index(segments=(), version=VERSION, state="ready"):
    return {"state": state, "index_version": version, "segments": list(segments)}


def segment(start, text):
    return {"start": start, "end": start + 1, "text": text}


class Matrix(list):
    def __matmul__(self, vector):
        return [sum(a * b for a, b in zip(row, vector)) for row in self]


def image_index(frames, crops=()):
    current = index()
    current.update(frame_vectors=Matrix([[score] for _, score in frames]),
                   frame_times=[at for at, _ in frames],
                   crop_vectors=Matrix([[score] for _, score in crops]),
                   crop_times=[at for at, _ in crops])
    return current


class SearchTest(unittest.TestCase):
    def test_bad_requests(self):
        for ids in (None, "all", {}, [A, 5], ["A" * 32], ["a" * 31], [A] * 5001):
            with self.subTest(ids=ids):
                with self.assertRaises(search.InvalidRequest):
                    search.validate_request({"video_ids": ids, "query": "hi"})
        with self.assertRaises(search.InvalidRequest):
            search.validate_request({"query": "hi"})
        for field in ({"sources": []}, {"sources": ["image", []]},
                      {"top": True}, {"top": 51}, {"query": " "}):
            request = {"video_ids": [A], "query": "hi"}
            request.update(field)
            with self.subTest(field=field), self.assertRaises(search.InvalidRequest):
                search.validate_request(request)

    def test_empty_list_does_not_lookup_or_encode(self):
        def unexpected(*args):
            self.fail("unexpected lookup or model load")
        result = search.search({"video_ids": [], "query": "hello"},
                               unexpected, VERSION, unexpected)
        self.assertEqual(result, {"image": [], "speech": [], "searched": 0, "skipped": []})

    def test_only_requested_and_current_indexes_are_searched(self):
        indexes = {A: index([segment(0, "fehér furgon")]),
                   B: index([segment(0, "fehér furgon")]),
                   C: index([segment(0, "fehér furgon")], version="old")}
        looked_up = []
        def lookup(video_id):
            looked_up.append(video_id)
            return indexes.get(video_id)
        result = search.search({"video_ids": [A, C, "d" * 32], "query": "feher fur",
                                "sources": ["speech"]}, lookup, VERSION)
        self.assertEqual(looked_up, [A, C, "d" * 32])
        self.assertEqual([x["video_id"] for x in result["speech"]], [A])
        self.assertEqual(result["skipped"], [{"id": C, "why": "stale"},
                                             {"id": "d" * 32, "why": "unknown"}])

    def test_hungarian_prefix_and_adjacent_segments(self):
        segments = [segment(0, "A FEHÉR"), segment(2, "furgon megállt"),
                    segment(4, "egy kutya")]
        result = search.search({"video_ids": [A], "query": "feher fur",
                                "sources": ["speech"]}, lambda _: index(segments), VERSION)
        self.assertEqual(result["speech"], [{"video_id": A, "start": 0, "end": 3,
                                             "text": "A FEHÉR furgon megállt"}])

    def test_not_ready(self):
        result = search.search({"video_ids": [A], "query": "x", "sources": ["speech"]},
                               lambda _: index(state="analyzing"), VERSION)
        self.assertEqual(result["skipped"], [{"id": A, "why": "not_ready"}])
        self.assertEqual(result["searched"], 0)

    def test_merge_uses_best_moment_and_gap(self):
        hits = [(A, 0.0, 0.1, 0), (A, 5.0, 0.9, 5), (A, 11.0, 0.3, 11),
                (B, 4.0, 0.4, 4)]
        groups = search._merge_image_hits(hits, 10)
        self.assertEqual(groups[0], {"video_id": A, "start": 0.0, "end": 5.0,
                                     "at": 5.0, "score": 0.9, "thumb": 5})
        self.assertEqual(len(groups), 3)

    def test_image_search_with_mocked_model_and_numpy(self):
        fake_numpy = types.SimpleNamespace(asarray=lambda x: x, isfinite=math.isfinite)
        current = index()
        current.update(frame_vectors=Matrix([[1, 0], [0, 1]]), frame_times=[0, 7],
                       crop_vectors=Matrix([[0.5, 0]]), crop_times=[1])
        stale = dict(current, index_version="old")
        indexes = {A: current, B: stale, C: current}
        with patch.dict(sys.modules, {"numpy": fake_numpy}):
            result = search.search({"video_ids": [A, B], "query": "FEHÉR",
                                    "sources": ["image"]},
                                   indexes.get, VERSION, lambda _: [1, 0])
        self.assertEqual([hit["video_id"] for hit in result["image"]], [A, A])
        self.assertEqual(result["image"][0]["start"], 0)
        self.assertEqual(result["image"][0]["end"], 1)
        self.assertEqual(result["skipped"], [{"id": B, "why": "stale"}])

    def test_image_candidates_are_best_ten_per_video_before_merging(self):
        indexes = {
            A: image_index([(i * 10, 1 - i / 100) for i in range(60)]),
            B: image_index([(0, 0.1)]),
        }
        fake_numpy = types.SimpleNamespace(asarray=lambda x: x, isfinite=math.isfinite)
        with patch.dict(sys.modules, {"numpy": fake_numpy}):
            result = search.search({"video_ids": [A, B], "query": "car",
                                    "sources": ["image"], "top": 50},
                                   indexes.get, VERSION, lambda _: [1])
        self.assertEqual([(hit["video_id"], hit["at"]) for hit in result["image"]],
                         [(A, i * 10) for i in range(10)] + [(B, 0)])

    def test_duplicate_moments_use_best_score_before_candidate_limit(self):
        frames = [(i * 10, 0.5 - i / 100) for i in range(10)]
        crops = [(0, 0.9)] * 60 + [(90, 0.8)]
        fake_numpy = types.SimpleNamespace(asarray=lambda x: x, isfinite=math.isfinite)
        with patch.dict(sys.modules, {"numpy": fake_numpy}):
            result = search.search({"video_ids": [A], "query": "car",
                                    "sources": ["image"], "top": 50},
                                   lambda _: image_index(frames, crops),
                                   VERSION, lambda _: [1])
        self.assertEqual([(hit["at"], hit["score"]) for hit in result["image"]],
                         [(0, 0.9), (90, 0.8)] + frames[1:9])

    def test_crop_score_changes_selection_and_ties_use_earlier_moment(self):
        frames = [(i * 10, 0.4) for i in reversed(range(11))]
        fake_numpy = types.SimpleNamespace(asarray=lambda x: x, isfinite=math.isfinite)
        with patch.dict(sys.modules, {"numpy": fake_numpy}):
            result = search.search({"video_ids": [A], "query": "car",
                                    "sources": ["image"], "top": 50},
                                   lambda _: image_index(frames, [(100, 0.9)]),
                                   VERSION, lambda _: [1])
        self.assertEqual([hit["at"] for hit in result["image"]],
                         [100] + [i * 10 for i in range(9)])

    def test_selected_moments_merge_then_rank_and_apply_top(self):
        frames = [(0, 0.7), (5, 0.9), (10, 0.8), (20, 0.85)]
        fake_numpy = types.SimpleNamespace(asarray=lambda x: x, isfinite=math.isfinite)
        with patch.dict(sys.modules, {"numpy": fake_numpy}):
            result = search.search({"video_ids": [A, B], "query": "car",
                                    "sources": ["image"], "top": 2},
                                   {A: image_index(frames), B: image_index([(4, 0.95)])}.get,
                                   VERSION, lambda _: [1])
        self.assertEqual([(hit["video_id"], hit["start"], hit["end"], hit["at"])
                          for hit in result["image"]],
                         [(B, 4, 4, 4), (A, 0, 10, 5)])


if __name__ == "__main__":
    unittest.main()
