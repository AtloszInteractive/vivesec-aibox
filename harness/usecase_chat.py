"""The Office chat's retrieval, measured without a box, a model or a GPU (test
report K2 / R-K9).

    python usecase_eval.py chat --out <folder> [--layout cases|market] [--csv]
                                [--distractors] [--saved] [--holdout]

Each case's test prompt is asked the way the Office chat asks it, on the room
`select` builds (usecase_select.py: the RAG service's own store, the fallback
hashing embedding, no model). The passages that would go to the model are
compared with the case's own source files, for two retrievals:

- `old`: the chat before R-K9: the named files (named_files), one content
  search of the top 5 passages within 4000 tokens, then our own earlier
  outputs and the hidden files taken out of what came back;
- `new`: the adapter's chat_focus.retrieve, as the service calls it.

Every prompt is asked twice: as written, and with the case's code in front
("UC11: ...", how a tester points at a case on a drive where the files are
named `UC11__...`).

`--saved` puts each case's etalon into the box's save folder
(`ViveSec/2026-12/`), as the answers a tester saved earlier: they match the
question best, and are our own outputs, never sources.

Per case: the share of the passages from the case's own files, and the
outcome: `own` (only the case's files), `mixed` (the case's and another
case's), `wrong` (another case's and none of its own), `empty` (no passage).
The embedding is not the box's (bge-m3): the figures compare two versions on
the same room; a real box decides the absolute ones. The records quote the
test documents: `--out` outside the repository or under docs/.
"""
from __future__ import annotations

import os
import sys

import usecase_select
from usecase_select import DRIVE, CORPUS

TOP_K = 5
MAX_TOKENS = 4000
SAVE_FOLDER = "ViveSec/2026-12"
RESULT_FOLDER = "agent_outputs"
FOCUS_CASES = ("v1-UC03", "v1-UC11", "v1-UC19", "v2-UC03")


def saved_outputs(cases) -> dict:
    """{path: bytes}: each case's etalon in the save folder, named as the box
    names a saved chat answer ("2026-12-04 2023 <title>.docx")."""
    out = {}
    for number, case in enumerate(cases):
        if not case.folder:
            continue
        etalon = os.path.join(case.folder, "elvart_eredmeny", "%s_elvart_eredmeny.docx" % case.uc)
        if not os.path.isfile(etalon):
            continue
        with open(etalon, "rb") as handle:
            raw = handle.read()
        name = "2026-12-04 %04d %s.docx" % (2000 + number, usecase_select._slug(case.name)[:40])
        out["%s/%s/%s" % (DRIVE, SAVE_FOLDER, name)] = raw
    return out


class Search:
    """The RAG's /rag/search_context in process: (question, top_k, max_tokens,
    source_paths) -> contexts, as the adapter's search callable takes it."""

    def __init__(self, store):
        self.store = store
        self.calls = 0

    def __call__(self, question, top_k, max_tokens, source_paths=None, **options):
        self.calls += 1
        contexts, _ = self.store.search_context(CORPUS, question, top_k=top_k,
                                                max_context_tokens=max_tokens,
                                                source_paths=source_paths or None, **options)
        return contexts


def _source_files(question):
    """The adapter's llm.source_files (the RAG service has an llm module of its own)."""
    import importlib.util
    module = sys.modules.get("adapter_llm")
    if module is None:
        spec = importlib.util.spec_from_file_location(
            "adapter_llm", os.path.join(usecase_select.ADAPTER, "llm.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["adapter_llm"] = module
    return module.source_files(question)


def old_retrieve(question, paths, search, mirror):
    """The Office chat's retrieval before R-K9 (service._answer_turn)."""
    import named_files
    import workpack
    named = named_files.resolve(mirror, [DRIVE], question, fallback=_source_files(question))
    contexts = search(question, TOP_K, MAX_TOKENS, named)
    if not named:
        contexts = [c for c in contexts if not workpack.is_ai_output(
            c.get("source_path") or "", RESULT_FOLDER, [DRIVE])]
    return contexts, {"basis": "named" if named else "search"}


def new_retrieve(question, paths, search, mirror, headers=None):
    """The adapter's chat retrieval (chat_focus.retrieve), as the service calls it."""
    import chat_focus
    import named_files
    import workpack
    named = named_files.resolve(mirror, [DRIVE], question, fallback=_source_files(question))
    files = [p for p in paths if not workpack.is_ai_output(p, RESULT_FOLDER, [DRIVE])]
    keep = lambda path: bool(named) or not workpack.is_ai_output(  # noqa: E731
        path or "", RESULT_FOLDER, [DRIVE])
    options = dict(getattr(chat_focus, "SEARCH_OPTIONS", {}))
    contexts, info = chat_focus.retrieve(
        question, lambda q, k, t, p: search(q, k, t, p, **options), TOP_K, MAX_TOKENS, files,
        [DRIVE], named=named, keep=keep, headers=headers)
    return contexts, info


def owner_of(expected: dict) -> dict:
    return {path: case_id for case_id, paths in expected.items() for path in paths}


def score(case_id, variant, contexts, expected, owners, info) -> dict:
    own_paths = set(expected[case_id])
    got = [c.get("source_path") or "" for c in contexts]
    own = sum(1 for p in got if p in own_paths)
    foreign = sorted({owners[p] for p in got if p in owners and owners[p] != case_id})
    foreign_n = sum(1 for p in got if p in owners and owners[p] != case_id)
    other = len(got) - own - foreign_n
    if not got:
        outcome = "empty"
    elif own and foreign_n:
        outcome = "mixed"
    elif foreign_n:
        outcome = "wrong"
    elif own:
        outcome = "own"
    else:
        outcome = "other"
    return {"case": case_id, "variant": variant, "passages": len(got), "own": own,
            "foreign": foreign_n, "other": other, "foreign_cases": foreign,
            "share": own / len(got) if got else 0.0, "outcome": outcome,
            "files": got, "basis": (info or {}).get("basis")}


def totals(scores: list) -> dict:
    out = {"cases": len(scores)}
    for outcome in ("own", "mixed", "wrong", "empty", "other"):
        out[outcome] = sum(1 for s in scores if s["outcome"] == outcome)
    passages = sum(s["passages"] for s in scores)
    out["passages"] = passages
    out["own_share"] = (sum(s["own"] for s in scores) / passages) if passages else 0.0
    out["mean_share"] = (sum(s["share"] for s in scores) / len(scores)) if scores else 0.0
    return out


def summary_markdown(results: dict, setup: dict) -> str:
    lines = ["# Office chat retrieval without a box (K2 / R-K9)", ""]
    for key, value in sorted(setup.items()):
        lines.append("- %s: %s" % (key, value))
    lines += ["", "| Retrieval | Prompt | Cases | Own only | Mixed | Wrong case | Empty "
              "| Other | Own passages | Mean own share |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for (version, variant), scores in sorted(results.items()):
        t = totals(scores)
        lines.append("| %s | %s | %d | %d | %d | %d | %d | %d | %.2f | %.2f |" % (
            version, variant, t["cases"], t["own"], t["mixed"], t["wrong"], t["empty"],
            t["other"], t["own_share"], t["mean_share"]))
    lines += ["", "## The tester's cases", "",
              "| Case | Prompt | Retrieval | Outcome | Own / passages | Other cases | Basis |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for (version, variant), scores in sorted(results.items()):
        for s in scores:
            if s["case"] in FOCUS_CASES:
                lines.append("| %s | %s | %s | %s | %d/%d | %s | %s |" % (
                    s["case"], variant, version, s["outcome"], s["own"], s["passages"],
                    ", ".join(s["foreign_cases"]) or "-", s["basis"] or "-"))
    return "\n".join(lines) + "\n"


def measure(cases, out, write, layout="market", as_csv=False, distractors=False,
            saved=False, base=None, setup=None, versions=("old", "new")) -> int:
    usecase_select._paths()
    files, expected = usecase_select.build_room(cases, layout, as_csv, distractors, base)
    if saved:
        files.update(saved_outputs(cases))
    owners = owner_of(expected)
    sys.stderr.write("[chat] indexing %d files ...\n" % len(files))
    content = usecase_select.ContentSearch(files)
    search = Search(content.store)
    retrievals = {"old": old_retrieve, "new": new_retrieve}
    results = {}
    try:
        paths = sorted(files)
        mirror = usecase_select.Mirror(paths)
        headers = content.headers()
        retrievals["new"] = lambda q, p, s, m: new_retrieve(q, p, s, m, headers)
        for case in cases:
            prompts = {"plain": case.prompt, "coded": "%s: %s" % (case.uc, case.prompt)}
            for variant, prompt in prompts.items():
                for version in versions:
                    contexts, info = retrievals[version](prompt, paths, search, mirror)
                    row = score(case.case_id, variant, contexts, expected, owners, info)
                    results.setdefault((version, variant), []).append(row)
            write(os.path.join(out, case.case_id + ".chat.json"),
                  {key[0] + "/" + key[1]: rows[-1] for key, rows in results.items()})
    finally:
        content.close()
    setup = dict(setup or {}, layout=layout, csv=as_csv, distractors=distractors, saved=saved,
                 files=len(files), not_indexed=len(content.failed), top_k=TOP_K)
    summary = summary_markdown(results, setup)
    write(os.path.join(out, "chat-summary.json"), {
        "setup": setup,
        "totals": {"%s/%s" % key: totals(rows) for key, rows in results.items()},
        "cases": {"%s/%s" % key: rows for key, rows in results.items()}})
    write(os.path.join(out, "chat-summary.md"), summary)
    sys.stdout.write(summary)
    return 0
