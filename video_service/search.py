"""Model-independent request validation and ranking for video search.

The caller supplies a snapshot lookup and, for image searches, a text encoder.
The lookup must return None for an unknown id, or a mapping with ``state``,
``index_version`` and (for ready indexes) ``frame_vectors``, ``frame_times``,
``crop_vectors``, ``crop_times`` and ``segments``. Vector arrays are NumPy
arrays. Times correspond to the sampled frames; thumbnail numbers are their
zero-based frame indexes. No model is loaded by importing this module.
"""
import heapq
import itertools
import re
import unicodedata


_ID = re.compile(r"[0-9a-f]{32}\Z")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


class InvalidRequest(ValueError):
    pass


def validate_request(value):
    """Return a normalized search request, or raise InvalidRequest."""
    if not isinstance(value, dict):
        raise InvalidRequest()
    ids = value.get("video_ids")
    if (not isinstance(ids, list) or len(ids) > 5000 or
            any(not isinstance(item, str) or not _ID.fullmatch(item) for item in ids)):
        raise InvalidRequest()
    query = value.get("query")
    if not isinstance(query, str) or not 1 <= len(query) <= 300 or not query.strip():
        raise InvalidRequest()
    sources = value.get("sources", ["image", "speech"])
    if (not isinstance(sources, list) or not sources or
            any(not isinstance(source, str) or source not in ("image", "speech")
                for source in sources) or len(set(sources)) != len(sources)):
        raise InvalidRequest()
    top = value.get("top", 20)
    if type(top) is not int or not 1 <= top <= 50:
        raise InvalidRequest()
    # Do not look up an id more than once.
    return list(dict.fromkeys(ids)), query, sources, top


def _words(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    return _WORD.findall("".join(c for c in folded if not unicodedata.combining(c)))


def _speech_score(query_words, segments):
    """Return (matching word occurrences, tightest covering width), or None."""
    tokens = _words(" ".join(segment["text"] for segment in segments))
    prefixes = set(query_words)
    if not prefixes:
        return None
    counts = dict.fromkeys(prefixes, 0)
    matched = []
    occurrences = 0
    for token in tokens:
        matches = [prefix for prefix in prefixes if token.startswith(prefix)]
        matched.append(matches)
        if matches:
            occurrences += 1
    left = 0
    covered = 0
    best = None
    for right, matches in enumerate(matched):
        for prefix in matches:
            if counts[prefix] == 0:
                covered += 1
            counts[prefix] += 1
        while covered == len(prefixes):
            width = right - left + 1
            best = width if best is None else min(best, width)
            for prefix in matched[left]:
                counts[prefix] -= 1
                if counts[prefix] == 0:
                    covered -= 1
            left += 1
    return (occurrences, best) if best is not None else None


def _speech_hits(video_id, segments, query_words):
    singles = [_speech_score(query_words, [segment]) for segment in segments]
    for i, segment in enumerate(segments):
        if singles[i] is not None:
            yield (singles[i], {"video_id": video_id, "start": segment["start"],
                                "end": segment["end"], "text": segment["text"]})
        # A pair is useful only if neither segment already satisfies the query.
        if i + 1 < len(segments) and singles[i] is None and singles[i + 1] is None:
            pair = segments[i:i + 2]
            score = _speech_score(query_words, pair)
            if score is not None:
                yield (score, {"video_id": video_id, "start": segment["start"],
                               "end": pair[1]["end"],
                               "text": " ".join(s["text"].strip() for s in pair)})


def _merge_image_hits(hits, top):
    """Merge selected moments per video, using a five-second gap."""
    groups = []
    for video_id, at, score, thumb in sorted(hits, key=lambda x: (x[0], x[1], -x[2], x[3])):
        if groups and groups[-1]["video_id"] == video_id and at - groups[-1]["end"] <= 5:
            group = groups[-1]
            group["end"] = at
            if score > group["score"]:
                group.update(at=at, score=score, thumb=thumb)
        else:
            groups.append({"video_id": video_id, "start": at, "end": at,
                           "at": at, "score": score, "thumb": thumb})
    return sorted(groups, key=lambda x: (-x["score"], x["video_id"], x["start"]))[:top]


def search(request, lookup, index_version, encode_text=None, fps=1):
    """Search only requested indexes. ``lookup`` should return immutable snapshots.

    The encoder is invoked lazily and only when a ready, current index is searched.
    All frame and crop vectors must already be normalized as in the V0 harness.
    """
    ids, query, sources, top = validate_request(request)
    result = {"image": [], "speech": [], "searched": 0, "skipped": []}
    image_hits, speech_hits = [], []
    words = _words(query) if "speech" in sources else []
    vector = None
    np = None
    def speech_key(hit):
        return (-hit[0][0], hit[0][1], hit[1]["video_id"], hit[1]["start"])
    def image_key(hit):
        return (-hit[2], hit[0], hit[1], hit[3])
    for video_id in ids:
        index = lookup(video_id)
        if index is None:
            why = "unknown"
        elif index.get("state") != "ready":
            why = "not_ready"
        elif index.get("index_version") != index_version:
            why = "stale"
        else:
            result["searched"] += 1
            if "speech" in sources:
                speech_hits = heapq.nsmallest(
                    top, itertools.chain(speech_hits, _speech_hits(video_id, index.get("segments", []), words)),
                    key=speech_key)
            if "image" in sources:
                if encode_text is None:
                    raise ValueError("image search requires a text encoder")
                if vector is None:
                    # The import and model load happen only when image search is needed.
                    import numpy as np
                    vector = np.asarray(encode_text(query))
                moments = {}
                for kind in ("frame", "crop"):
                    vectors = np.asarray(index[kind + "_vectors"])
                    times = index[kind + "_times"]
                    if len(vectors) != len(times):
                        raise ValueError("inconsistent image index")
                    if not len(vectors):
                        continue
                    for at, score in zip(times, vectors @ vector):
                        at, score = float(at), float(score)
                        if not np.isfinite(at) or not np.isfinite(score):
                            raise ValueError("nonfinite image index")
                        if at not in moments or score > moments[at][2]:
                            moments[at] = (video_id, at, score, round(at * fps))
                image_hits.extend(heapq.nsmallest(10, moments.values(), key=image_key))
            continue
        result["skipped"].append({"id": video_id, "why": why})
    if "speech" in sources:
        result["speech"] = [hit for _, hit in speech_hits]
    if "image" in sources:
        result["image"] = _merge_image_hits(image_hits, top)
    return result
