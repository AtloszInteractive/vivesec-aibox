"""Cross-language search (AJ16, test 20): a question written in another language than
the documents it is about.

A Hungarian reseller knowledge pack asked in English found its answers worse than asked
in Hungarian (7 of 14 good against 20 of 26): the RAG's vector search (bge-m3) is
multilingual, but its keyword search is not, so an English question matched the pack by
its vectors alone, while the English words of other folders matched it by both.

When the passages of the question's first search are written mostly (MIN_SHARE of those
of a known language, at least MIN_PASSAGES) in another language than the question, the
question is translated into that language once (llm.translate_query) and every search of
the request sends the translation as an alternate (the RAG's `alternates`): one more
vector run and its words in the keyword search. Nothing is translated when the passages
are in the question's language, when no language is recognised, or when the model call
fails: the search stays as it was. ADAPTER_CROSS_LINGUAL=off turns it off.
"""
import os

MIN_SHARE = 0.5
MIN_PASSAGES = 2
# How much of a passage the language is told from.
SAMPLE_CHARS = 2000


def enabled(env=None):
    """ADAPTER_CROSS_LINGUAL: on unless set to off (or 0, false, no)."""
    raw = ((env if env is not None else os.environ).get("ADAPTER_CROSS_LINGUAL") or "on")
    return raw.strip().lower() not in ("off", "0", "false", "no")


def target(question_lang, contexts, lang_of):
    """The language the passages are written in when it is not the question's: the
    most frequent one, if it holds MIN_SHARE of the passages of a known language and
    at least MIN_PASSAGES of them; else ''."""
    if not question_lang or lang_of is None:
        return ""
    counts = {}
    for context in contexts or ():
        lang = lang_of((context.get("text") or "")[:SAMPLE_CHARS])
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    known = sum(counts.values())
    if not known:
        return ""
    count, lang = max((n, name) for name, n in counts.items())
    if lang == question_lang or count < MIN_PASSAGES or count < MIN_SHARE * known:
        return ""
    return lang


def prepare(question, contexts, question_lang, lang_of, translate):
    """{"lang": language, "alternates": [translation]} when the question is to be
    searched in the passages' language too (target), {} otherwise. `contexts`: the
    passages of the question's first search; `translate(text, lang)` returns the
    translation or '' (llm.translate_query)."""
    lang = target(question_lang, contexts, lang_of)
    if not lang:
        return {}
    text = translate(question, lang)
    if not text:
        return {"lang": lang, "alternates": [], "failed": True}
    return {"lang": lang, "alternates": [text]}
