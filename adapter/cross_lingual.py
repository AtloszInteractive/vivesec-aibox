"""Cross-language search (AJ16, test 20): a question written in another language than
the documents it is about.

A Hungarian reseller knowledge pack asked in English found its answers worse than asked
in Hungarian (7 of 14 good against 20 of 26): the RAG's vector search (bge-m3) is
multilingual, but its keyword search is not, so an English question matched the pack by
its vectors alone, while the English words of other folders matched it by both.

When the passages of the question's first search contain another language
(MIN_PASSAGES of it, or one clear passage), the question is translated into that language
(llm.translate_query) and every search of the request sends the translations as
alternates (the RAG's `alternates`): more vector runs and their words in the keyword
search. At most ALTERNATES_MAX languages are tried, strongest first. Nothing is
translated when the passages are in the question's language, when no language is
recognised, or when every model call fails: the search stays as it was.
ADAPTER_CROSS_LINGUAL=off turns it off.
"""
import os

MIN_PASSAGES = 2
# A single highly similar foreign passage is enough when the first pool is otherwise
# distractor-language material. Translation adds a search alternate, not authority.
MIN_STRONG_SCORE = 0.55
ALTERNATES_MAX = 2
# How much of a passage the language is told from.
SAMPLE_CHARS = 2000


def enabled(env=None):
    """ADAPTER_CROSS_LINGUAL: on unless set to off (or 0, false, no)."""
    raw = ((env if env is not None else os.environ).get("ADAPTER_CROSS_LINGUAL") or "on")
    return raw.strip().lower() not in ("off", "0", "false", "no")


def targets(question_lang, contexts, lang_of):
    """Languages of the passages other than the question's, most frequent first."""
    if not question_lang or lang_of is None:
        return []
    counts, strongest = {}, {}
    for context in contexts or ():
        lang = lang_of((context.get("text") or "")[:SAMPLE_CHARS])
        if not lang:
            continue
        counts[lang] = counts.get(lang, 0) + 1
        try:
            score = float(context.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        strongest[lang] = max(strongest.get(lang, 0.0), score)
    candidates = [lang for lang, count in counts.items()
                  if lang != question_lang
                  and (count >= MIN_PASSAGES
                       or strongest.get(lang, 0.0) >= MIN_STRONG_SCORE)]
    return sorted(candidates, key=lambda lang: (-counts[lang],
                                                 -strongest.get(lang, 0.0), lang))[:ALTERNATES_MAX]


def target(question_lang, contexts, lang_of):
    """The strongest passage language other than the question's, or ''."""
    found = targets(question_lang, contexts, lang_of)
    return found[0] if found else ""


def prepare(question, contexts, question_lang, lang_of, translate):
    """{"lang": language, "alternates": [translation]} when the question is to be
    searched in the passages' language too (target), {} otherwise. `contexts`: the
    passages of the question's first search; `translate(text, lang)` returns the
    translation or '' (llm.translate_query)."""
    languages = targets(question_lang, contexts, lang_of)
    if not languages:
        return {}
    translated = [(lang, translate(question, lang)) for lang in languages]
    alternates = [text for _, text in translated if text]
    if not alternates:
        return {"lang": languages[0], "alternates": [], "failed": True}
    result = {"lang": next(lang for lang, text in translated if text),
              "alternates": alternates}
    failed = [name for name, text in translated if not text]
    if failed:
        result["failed_languages"] = failed
    return result
