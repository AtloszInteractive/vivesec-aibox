#!/usr/bin/env python3
"""Measure cross-language retrieval on a reseller knowledge pack."""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORPUS = "knowledge-pack-v3"
DRIVE = "/drives/knowledge"
TOP_K = 8
MAX_TOKENS = 4000


def _paths():
    for path in (os.path.join(ROOT, "poc"), os.path.join(ROOT, "rag_service"),
                 os.path.join(ROOT, "adapter")):
        if path not in sys.path:
            sys.path.insert(0, path)


def load_cases():
    with open(os.path.join(HERE, "knowledge_pack_v3.json"), encoding="utf-8") as handle:
        return json.load(handle)


def load_pack(folder):
    files = {}
    for current, _, names in os.walk(folder):
        for name in names:
            if not name.lower().endswith(".md"):
                continue
            absolute = os.path.join(current, name)
            relative = os.path.relpath(absolute, folder).replace(os.sep, "/")
            with open(absolute, "rb") as handle:
                files["%s/%s" % (DRIVE, relative)] = handle.read()
    return files


def code_of(path):
    match = re.search(r"ViVeSec_(\d\d-\d\d)_", path)
    return match.group(1) if match else ""


def make_index(files, persist):
    _paths()
    import llm  # noqa: F401 -- preserve adapter/llm.py before sqlite_store adds poc/
    import store  # noqa: F401 -- must load the RAG store before sqlite_store adds poc/
    import sqlite_store

    index = sqlite_store.SqliteVecStore(persist)
    if persist:
        stored = {row[0] for row in index._conn.execute(
            "SELECT source_path FROM documents WHERE corpus_id=? AND tenant_id=? AND file=1",
            (CORPUS, "default"))}
        if stored:
            if stored != set(files):
                index._conn.close()
                raise ValueError("persisted index is for a different knowledge pack")
            return index
    for path, raw in sorted(files.items()):
        index.ingest_content(CORPUS, "default", path, path.rsplit("/", 1)[-1], raw,
                             {"size": len(raw)})
    return index


def search_for(index, question, alternates=None):
    import chat_focus

    contexts, debug = index.search_context(
        CORPUS, question, top_k=TOP_K, max_context_tokens=MAX_TOKENS,
        alternates=alternates or None, lexical_stems=chat_focus.SEARCH_OPTIONS.get(
            "lexical_stems", False))
    return contexts, debug


def retrieve(index, case, files, live_translations=False):
    import chat_focus
    import cross_lingual
    import llm

    question = case["question"]
    lang = case["language"]
    cross = {}

    def search(text, top_k, max_tokens, paths):
        contexts, debug = index.search_context(
            CORPUS, text, top_k=top_k, max_context_tokens=max_tokens,
            source_paths=paths or None, alternates=cross.get("alternates"),
            **chat_focus.SEARCH_OPTIONS)
        return contexts

    def retarget(contexts):
        if case.get("alternate") and not live_translations:
            cross.update(lang="Hungarian", alternates=[case["alternate"]])
        else:
            cross.update(cross_lingual.prepare(question, contexts, lang, llm.detect_lang,
                                               llm.translate_query))
        if not cross.get("alternates"):
            return None
        return search, cross["alternates"][0]

    contexts, info = chat_focus.retrieve(
        question, search, TOP_K, MAX_TOKENS, sorted(files), [DRIVE],
        lang=lang, lang_of=llm.detect_lang, retarget=retarget)
    if cross:
        info["cross_lingual"] = cross
    return contexts, info


def evaluate(index, cases, files, answers=False, live_translations=False):
    import llm

    rows = []
    for case in cases:
        contexts, info = retrieve(index, case, files, live_translations)
        found = [code_of(c.get("source_path") or "") for c in contexts]
        must_find = case.get("must_find") or []
        traps = case.get("traps") or []
        row = {
            "id": case["id"],
            "language": case["language"],
            "question": case["question"],
            "found": found,
            "missing": [code for code in must_find if code not in found],
            "trap_hits": [code for code in traps if code in found],
            "must_find": must_find,
            "traps": traps,
            "pass": not any(code not in found for code in must_find),
            "retrieval": info,
        }
        if answers:
            answer, backend = llm.generate(
                case["question"], contexts, lang=case["language"], profile="grounded",
                office={"drives": ["knowledge"]})
            row["answer"] = answer or ""
            row["backend"] = backend
            folded = (answer or "").casefold()
            row["not_found"] = any(marker in folded for marker in (
                "not found", "no relevant passage", "nem találtam",
                "nincs releváns", "keine relevante stelle", "ingen relevant passage"))
            row["answer_language"] = llm.detect_lang(answer or "")
            row["language_pass"] = row["answer_language"] in ("", case["language"])
        rows.append(row)
    return rows


def write_report(out, rows, args):
    os.makedirs(out, exist_ok=True)
    totals = {
        "questions": len(rows),
        "retrieval_pass": sum(row["pass"] for row in rows),
        "missing": sum(bool(row["missing"]) for row in rows),
        "trap_hits": sum(bool(row["trap_hits"]) for row in rows),
    }
    if args.answers:
        totals["not_found"] = sum(row.get("not_found", False) for row in rows)
    setup = {"pack": os.path.abspath(args.pack), "top_k": TOP_K,
             "backend": os.environ.get("VIVESEC_BACKEND", "auto"),
             "embed_model": os.environ.get("VIVESEC_EMBED_MODEL", "bge-m3")}
    with open(os.path.join(out, "knowledge-pack-v3.json"), "w", encoding="utf-8") as handle:
        json.dump({"setup": setup, "totals": totals, "rows": rows}, handle,
                  ensure_ascii=False, indent=2)
    lines = ["# Knowledge pack v3 retrieval", "",
             "- Questions: %(questions)d" % totals,
             "- Retrieval pass: %(retrieval_pass)d/%(questions)d" % totals,
             "- Missing: %(missing)d" % totals,
             "- Trap hits: %(trap_hits)d" % totals]
    if args.answers:
        lines.append("- Not found: %(not_found)d/%(questions)d" % totals)
    lines += ["", "| ID | Pass | Must find | Found | Traps |", "| --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append("| %s | %s | %s | %s | %s |" % (
            row["id"], "yes" if row["pass"] else "**no**",
            ", ".join(row["must_find"]) or "-", ", ".join(row["found"]) or "-",
            ", ".join(row["trap_hits"]) or "-"))
    with open(os.path.join(out, "knowledge-pack-v3.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(json.dumps(totals, ensure_ascii=False, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", required=True, help="HU knowledge-pack root")
    parser.add_argument("--out", required=True)
    parser.add_argument("--persist", help="SQLite index to reuse")
    parser.add_argument("--answers", action="store_true")
    parser.add_argument("--live-translations", action="store_true")
    parser.add_argument("--ids", nargs="+")
    args = parser.parse_args()
    cases = load_cases()
    if args.ids:
        selected = set(args.ids)
        cases = [case for case in cases if case["id"] in selected]
    files = load_pack(args.pack)
    index = make_index(files, args.persist)
    try:
        write_report(args.out, evaluate(index, cases, files, args.answers,
                                         args.live_translations), args)
    finally:
        index._conn.close()


if __name__ == "__main__":
    main()
