"""Scoring of the video analysis measurement (E71 V0), pure stdlib.

Speech: the word error rate against a manual transcript. Visual search: whether a
labelled scene is among the first results, after neighbouring hits of one video are
merged into one result the way the product would show them.
"""
import re
import unicodedata

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def words(text):
    """Lower-case words without punctuation; accents stay, they matter in Hungarian."""
    return _WORD.findall(unicodedata.normalize("NFC", text or "").lower())


def edit_distance(reference, hypothesis):
    row = list(range(len(hypothesis) + 1))
    for i, ref in enumerate(reference, 1):
        previous, row[0] = row[0], i
        for j, hyp in enumerate(hypothesis, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (ref != hyp))
    return row[-1]


def word_errors(reference, hypothesis):
    """(errors, reference words). With an empty reference every written word is an error."""
    ref, hyp = words(reference), words(hypothesis)
    return edit_distance(ref, hyp), len(ref)


def merge_hits(hits, gap):
    """[(video, start, end, score, peak time)] by score from [(video, time, score)]: hits of
    one video at most `gap` seconds apart are one result, shown at its best moment."""
    out = []
    for video, at, score in sorted(hits):
        last = out[-1] if out else None
        if last and last[0] == video and at - last[2] <= gap:
            last[2] = at
            if score > last[3]:
                last[3], last[4] = score, at
        else:
            out.append([video, at, at, score, at])
    return [tuple(item) for item in sorted(out, key=lambda item: -item[3])]


def first_rank(results, truths, tolerance):
    """1-based rank of the first result whose best moment is in a labelled span
    [(video, start, end)] widened by `tolerance` seconds, or None."""
    for rank, (video, _start, _end, _score, peak) in enumerate(results, 1):
        for name, start, end in truths:
            if video == name and start - tolerance <= peak <= end + tolerance:
                return rank
    return None


def summarize(ranks, top=5):
    """{queries, hits, rate} for the ranks of the queries that have an answer."""
    found = sum(1 for rank in ranks if rank is not None and rank <= top)
    return {"queries": len(ranks), "hits": found,
            "rate": round(found / len(ranks), 3) if ranks else None}


def separation(positive, negative):
    """How well the best score tells an answerable query from one without an answer: the
    share of (positive, negative) pairs in the right order (0.5 = no better than chance)."""
    pairs = [(p > n) + 0.5 * (p == n) for p in positive for n in negative]
    return round(sum(pairs) / len(pairs), 3) if pairs else None
