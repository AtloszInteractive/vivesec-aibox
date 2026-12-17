import collections
import os
import re
import threading
import unicodedata


def terms(question, limit=32):
    normalized = unicodedata.normalize("NFKD", question.casefold())
    normalized = "".join(character for character in normalized if not unicodedata.combining(character))
    return list(dict.fromkeys(re.findall(r"[^\W_]{2,}", normalized)))[:limit]


# -- word stems for the keyword search (R-K11) ----------------------------------
# Hungarian (and German, Danish) words carry their endings: "titkosítással",
# "vivesecboxon", "jelszót" never equal the document's "titkosítást",
# "ViVeSecBox", "jelszavamat", so an exact keyword search misses the passage the
# question is about. A caller that asks for stems (the Office chat) gets each
# longer word as a prefix: the word without its last STEM_CUT characters, at
# least STEM_MIN - 1 kept. No dictionary, no language guess: deterministic.
STEM_MIN = 6
STEM_CUT = 4


def stem(term):
    """(text, prefix): the keyword a term searches with."""
    if len(term) < STEM_MIN:
        return term, False
    return term[:max(STEM_MIN - 1, len(term) - STEM_CUT)], True


def stems(question, limit=32):
    """The question's keywords as (text, prefix) pairs, without repeats."""
    return list(dict.fromkeys(stem(term) for term in terms(question, limit)))


def stem_matches(key, words):
    """Does one keyword (stem()) match a chunk's set of terms()?"""
    text, prefix = key
    return any(word.startswith(text) for word in words) if prefix else text in words


# 42/6 (AE12): the query repair (reaccent) reads a one-letter typo of a corpus word
# as that word; the keyword search looks for both, the typed word and the repaired one.
REPAIRED_TERMS = 8


def repaired_terms(question, repaired):
    """The terms() of the repaired questions that the question itself does not have
    (accents do not count: terms() drops them), at most REPAIRED_TERMS."""
    typed = set(terms(question, limit=None))
    extra = []
    for text in repaired:
        extra += [term for term in terms(text or "", limit=None)
                  if term not in typed and term not in extra]
    return extra[:REPAIRED_TERMS]


def lexical_terms(question, repaired=(), with_stems=False, alternates=()):
    """The keywords the lexical search runs with: the question's terms() (or
    stems()), those of its repaired forms (repaired_terms) and every term of its
    `alternates` (the question in another language, see ALTERNATES_MAX)."""
    extra = repaired_terms(question, repaired)
    other = [term for text in alternates for term in terms(text or "")]
    if with_stems:
        return list(dict.fromkeys(stems(question) + [stem(term) for term in extra + other]))
    return list(dict.fromkeys(terms(question) + extra + other))


# AJ16 (test 20, a Hungarian reseller pack asked in English): the keyword search
# cannot match across languages, so an English question found the pack's passages
# by their vectors only, while an English test folder's words matched it. The
# caller (the adapter) may send the question as written in the corpus's language
# too ("alternates"): each is searched as one more sub-question (its own vector
# run, interleaved) and its words join the keyword search. At most this many, each
# at most ALTERNATE_CHARS long.
ALTERNATES_MAX = 2
ALTERNATE_CHARS = 1000


def alternates_of(values):
    """The usable alternates of a request: nonempty strings, trimmed, at most
    ALTERNATES_MAX; anything else gives none."""
    out = []
    for value in values or ():
        if isinstance(value, str) and value.strip():
            text = value.strip()[:ALTERNATE_CHARS]
            if text not in out:
                out.append(text)
    return out[:ALTERNATES_MAX]


def match_source(path, sources):
    normalized = (path or "").replace("\\", "/").casefold()
    return not sources or any(
        normalized == source.replace("\\", "/").casefold()
        if "/" in source.replace("\\", "/")
        else normalized.rsplit("/", 1)[-1] == source.casefold()
        for source in sources)


# -- spreading the context over documents --------------------------------------
# One file with many alike chunks (an 80-chunk order export) must not take every
# slot from another file the question also needs (the one-chunk stock list).
# A document keeps at most half of a small result and at first one passage in a
# larger one when another document comes close to the best hit (RAG_SPREAD_MARGIN
# of cosine score) or is a top keyword match; otherwise the slots stay with it.
# The ranking itself is untouched: the wider search only brings candidates of
# other documents for those freed slots.
LEXICAL_RESCUE = 3
SPREAD_MARGIN_DEFAULT = 0.08


def spread_margin(env=None):
    """RAG_SPREAD_MARGIN: 0 turns spreading off; empty or invalid takes the default."""
    raw = ((env if env is not None else os.environ).get("RAG_SPREAD_MARGIN") or "").strip()
    try:
        value = float(raw) if raw else SPREAD_MARGIN_DEFAULT
    except ValueError:
        return SPREAD_MARGIN_DEFAULT
    return value if 0 <= value <= 1 else SPREAD_MARGIN_DEFAULT


def pool_size(k):
    """Dense and keyword candidates per sub-question that the ranking fuses."""
    return min(max(k * 8, 40), 256)


def spread_pool_size(k, margin):
    """How far the dense search looks for other documents to spread to (the
    other document's chunk may rank far below the crowded one's)."""
    if margin > 0 and k >= 2:
        return min(max(k * 24, 120), 256)
    return pool_size(k)


def spread(pool, k, margin, document=None, lexical_rank=None):
    """`pool`: candidate contexts in rank order (each with a `score`). Returns
    them reordered: the k to use first, in rank order, then the rest."""
    document = document or (lambda c: c.get("doc_id") or c.get("source_path"))
    lexical_rank = lexical_rank or (lambda c: None)
    if margin <= 0 or k < 2 or len(pool) <= k:
        return pool
    cap = (k + 1) // 2 if k < 6 else 1
    chosen = list(range(k))
    counts = {}
    for i in chosen:
        counts[document(pool[i])] = counts.get(document(pool[i]), 0) + 1
    top = max(pool[i]["score"] for i in chosen)
    for i in range(k, len(pool)):
        over = [doc for doc, n in counts.items() if n > cap]
        if not over:
            break
        doc = document(pool[i])
        if doc in counts:
            continue
        rank = lexical_rank(pool[i])
        if not (pool[i]["score"] >= top - margin or (rank is not None and rank <= LEXICAL_RESCUE)):
            continue
        crowded = max(over, key=lambda d: counts[d])
        dropped = max(j for j in chosen if document(pool[j]) == crowded)
        chosen.remove(dropped)
        counts[crowded] -= 1
        chosen.append(i)
        counts[doc] = 1
    chosen.sort()
    picked = set(chosen)
    return [pool[i] for i in chosen] + [c for i, c in enumerate(pool) if i not in picked]


def fuse(dense, lexical, evidence=()):
    scores = {}
    for run, weight in [(dense, 1.0), (lexical, 2.0)]:
        for rank, chunk_id in enumerate(dict.fromkeys(run), 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (60 + rank)
    ranked = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return list(dict.fromkeys(list(evidence)[:3] + ranked))


# -- the same question, the same passages (36/1, Z1) -----------------------------------
# A run of the same request must get the same passages in the same order. Two things
# broke that: hits of an equal cosine score kept the order the index handed them over
# in (the vec0 KNN's, a corpus's), and the question was embedded again at every search,
# on a model server that batches requests and so gives a few ulps more or less each
# time: enough to swap two passages a hair apart, or to move one across the k-th place.
# The score is compared at SCORE_DIGITS (the precision a hit reports) with the chunk id
# deciding a tie, and a question's vector is computed once per process (QueryVectors).
SCORE_DIGITS = 6
QUERY_VECTORS_MAX = 256


def rank_key(score, chunk_id):
    """Sort key of a hit, best first: the score, then the chunk id."""
    return -round(float(score), SCORE_DIGITS), str(chunk_id)


class QueryVectors:
    """The vectors of the last QUERY_VECTORS_MAX questions, by embedding backend and
    text; a failed (empty) vector is not kept."""

    def __init__(self, size=QUERY_VECTORS_MAX):
        self.size = size
        self._vectors = collections.OrderedDict()
        self._lock = threading.Lock()

    def get(self, backend, texts, embed):
        """The vector of each text, in order; `embed(texts)` computes the missing ones
        in one call."""
        texts = list(texts)
        out, missing = [None] * len(texts), []
        with self._lock:
            for index, text in enumerate(texts):
                vector = self._vectors.get((backend, text))
                if vector is None:
                    missing.append(index)
                else:
                    self._vectors.move_to_end((backend, text))
                    out[index] = list(vector)
        if missing:
            wanted = list(dict.fromkeys(texts[index] for index in missing))
            computed = dict(zip(wanted, embed(wanted)))
            with self._lock:
                for text, vector in computed.items():
                    if vector:
                        self._vectors[(backend, text)] = tuple(vector)
                        self._vectors.move_to_end((backend, text))
                while len(self._vectors) > self.size:
                    self._vectors.popitem(last=False)
            for index in missing:
                vector = computed.get(texts[index])
                out[index] = list(vector) if vector else vector
        return out

# -- full-coverage matching (match_chunks) ------------------------------------
# A term matches a chunk when every word of it starts a word of the chunk
# (inflected Hungarian: "BalĂˇzs" finds "BalĂˇzzsal" only through the stem, but
# "lĂˇtogatĂˇs" finds "lĂˇtogatĂˇsai"), the words lying close together. Short words
# must match whole, or "Kis" would find every "kisebb". The JSON store and the
# FTS5 query of the SQLite store implement the same rule.
PREFIX_MIN = 4
NEAR_SLACK = 2
MAX_MATCH_TERMS = 20


def _folded(text):
    normalized = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(character for character in normalized if not unicodedata.combining(character))


def tokens(text):
    """Every folded word of a text, in order (repeats kept, unlike terms())."""
    return re.findall(r"[^\W_]+", _folded(text))


def term_words(term):
    return [w for w in tokens(term) if len(w) >= 2][:8]


def _word_ok(pattern, word):
    return word.startswith(pattern) if len(pattern) >= PREFIX_MIN else word == pattern


def chunk_matches(chunk_words, match_terms, mode="any"):
    """Does a chunk (its tokens()) match the terms; mode any|all."""
    results = []
    for term in match_terms:
        words = term_words(term)
        if not words:
            continue
        span = len(words) - 1 + NEAR_SLACK
        hit = any(all(any(_word_ok(w, x) for x in chunk_words[start:start + span + 1])
                      for w in words)
                  for start in range(len(chunk_words)))
        results.append(hit)
    if not results:
        return False
    return all(results) if mode == "all" else any(results)


def fts_query(match_terms, mode="any"):
    """The FTS5 MATCH expression of the same rule; "" when no term has a word."""
    parts = []
    for term in match_terms:
        words = term_words(term)
        if not words:
            continue
        phrases = ['"%s"%s' % (w, "*" if len(w) >= PREFIX_MIN else "") for w in words]
        parts.append(phrases[0] if len(phrases) == 1
                     else "NEAR(%s, %d)" % (" ".join(phrases), NEAR_SLACK))
    if not parts:
        return ""
    return "text : (%s)" % (" AND " if mode == "all" else " OR ").join(parts)


def under_any(path, prefixes):
    """Segment-aware: the path is one of the prefixes or lies below one."""
    path = (path or "").rstrip("/")
    return not prefixes or any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/")
                               for p in prefixes)
