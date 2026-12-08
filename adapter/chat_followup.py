"""An Office chat follow-up that only reshapes the previous answer (test 5, Q10/T06).

"Tedd táblázatba", "Word-fájlként", "rövidítsd le": the user wants the answer just
given in another form, not a new search. Before this, such a message went to the
condense step and either searched the whole scope again with the rewritten question
(other files, a saved answer of an earlier day: a date changed silently) or was
taken for a turn about the conversation itself, answered on the hybrid profile from
the history alone, without a passage, a citation or the number check, and marked as
general knowledge.

`reshape()` gives such a message the passages the previous answer cited and their
files, so the box answers it on the grounded path, from the same sources and inside
the same scope, and checks its figures against them. Deterministic, no model call.
"""
import re
import unicodedata

# Why an Office hybrid chat message was answered from the sources only
# (service: `office_source_bound`, next to office_grounding's reasons).
REASON_FOLLOW_UP = "follow-up"
REASON_CONVERSATION = "conversation"

# A message this long is a new request, not a change of form.
MAX_WORDS = 12
# The previous answer's chain: a reshape of a reshape still points at the sources
# of the answer that had them.
MAX_EXCHANGES = 6
MAX_CHUNKS = 8

# The form the user asks for (accent-folded, lowercase). "táblázatban" is left out:
# "melyik táblázatban van…?" asks about the documents.
_FORM = re.compile(
    r"(?<![a-z0-9])(?:"
    # Hungarian
    r"tablazat(?:ba|kent|os(?:an| formaban)?)"
    r"|(?:word|docx|pdf|excel|xlsx|pptx|powerpoint|markdown)[- ]?"
    r"(?:fajl(?:kent|ba)?|dokumentum(?:kent|ba)?|formaban|kent|be|ba|ben)"
    r"|fajlkent|fajlba|dokumentumkent"
    r"|rovidebb(?:en)?|rovidits\w*|tomorits\w*|tomorebb(?:en)?"
    r"|pontokba|pontokban|felsorolas(?:kent|ba)|listakent|listaba"
    r"|fogalmazd at|ird at|formazd\w*"
    # English
    r"|(?:as|in|into) (?:a )?(?:table|list|bullet points|word|docx|pdf|file|document)"
    r"|tabular|shorten|shorter|reformat|rephrase"
    # German
    r"|(?:als|in einer?) (?:tabelle|liste|word|docx|pdf|datei|dokument)"
    r"|tabellarisch|kurzer|kurze sie|stichpunkt\w*|umformulier\w*"
    # Danish
    r"|(?:som|i en?) (?:tabel|liste|word|docx|pdf|fil|dokument)"
    r"|kortere|forkort\w*|omformuler\w*"
    r")(?![a-z0-9])")
_FILENAME = re.compile(r"\.(?:docx?|pdf|xlsx?|pptx?|txt|md|csv)\b", re.I)


def fold(text):
    plain = unicodedata.normalize("NFKD", (text or "").casefold())
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())


def reshapes(message):
    """Does the message only ask for the previous answer in another form?"""
    text = fold(message)
    if not text or _FILENAME.search(text) or len(text.split()) > MAX_WORDS:
        return False
    return _FORM.search(text) is not None


def _exchanges(history):
    """(user turn, assistant turn) pairs of the history, newest first; a task's
    turns end the chain (R-M7 gives a task result its own way)."""
    turns = list(history or [])
    pairs = []
    i = len(turns) - 1
    while i >= 1 and len(pairs) < MAX_EXCHANGES:
        answer, asked = turns[i], turns[i - 1]
        if answer.get("role") != "assistant" or asked.get("role") != "user":
            break
        if answer.get("task") or asked.get("task"):
            break
        pairs.append((asked, answer))
        i -= 2
    return pairs


def reshape(message, history, corpus_ids, visible):
    """The sources of the answer a reshaping message refers to, or None.

    {"ids": [chunk ids], "paths": [files], "question": the request they answered}.
    The chain is walked back only over reshaping messages: "tedd táblázatba" after
    an answer that cited nothing (general knowledge, nothing found) has no sources,
    and an older answer's are not taken in its place. A chunk outside `corpus_ids`
    or a file `visible(path)` refuses is left out (the RAG checks the chunks again
    against the request's scope and access); none left: None."""
    if not reshapes(message):
        return None
    allowed = set(corpus_ids or ())
    pairs = _exchanges(history)
    for at, (asked, answer) in enumerate(pairs):
        sources = answer.get("sources") or []
        if sources:
            ids, paths = [], []
            for source in sources:
                chunk_id, path = source.get("chunk_id"), source.get("source_path")
                if (not chunk_id or not path or source.get("corpus_id") not in allowed
                        or not visible(path)):
                    continue
                if chunk_id not in ids:
                    ids.append(chunk_id)
                if path not in paths:
                    paths.append(path)
            if not ids:
                return None
            # The search question: the request the chain started from, not "tedd táblázatba".
            question = next((q.get("content") for q, _ in pairs[at:]
                             if (q.get("content") or "").strip() and not reshapes(q["content"])),
                            asked.get("content") or message)
            return {"ids": ids[:MAX_CHUNKS], "paths": paths, "question": question}
        if not reshapes(asked.get("content")):
            return None
    return None


def evidence_first(contexts, ids):
    """The previous answer's passages first, in the order it had them, then the
    other passages of the same files: the cited ones stay [#1]..."""
    order = {chunk_id: rank for rank, chunk_id in enumerate(ids)}
    cited = sorted((c for c in contexts if c.get("chunk_id") in order),
                   key=lambda c: order[c["chunk_id"]])
    return cited + [c for c in contexts if c.get("chunk_id") not in order]


def sourced(history):
    """Did an answer of this conversation cite the documents?"""
    return any(turn.get("role") == "assistant" and turn.get("sources")
               for turn in history or [])
