# Project Agent & Cost Optimization Rules

## Model & Subagent Delegation
You are orchestrating a local document-processing harness backed by Qwen4-35B-A3B on a DGX Spark (max 4 parallel background slots). Follow these strict cost-control rules:

1. **NEVER use Claude Opus 5.5 or Claude Sonnet 5.5 for:**
   - Codebase searches, grep/file lookups, or log reading.
   - Running batch calibration tasks (`kalibrálás`, `pótmunka`, `no result` checks).
   - Routine Python test script writing or refactoring.
2. **Always delegate by task type:**
   - **Repo search, log inspection, batch doc checks:** Delegate to `@worker` (`MAI Code 2 Flash`) or `@spark-local` (`Qwen 4 (DGX Spark)`).
   - **Harness code, Python pipeline, parser fixes:** Delegate to `@coder` (`GPT-6.1 Terra`).
   - **Visual PDF/image ground-truth verification:** Delegate to `@vision-judge` (`GPT-6.1 Terra`).
   - **Architecture & ambiguous edge cases only:** Use `Claude Opus 5.5` strictly after subagents have gathered the relevant snippets.
3. **Context Hygiene:**
   - Never paste full raw logs or multi-page extracted JSONs into the main orchestrator thread. Have `@worker` summarize failures into a compact diff/report first.
4. **Local Qwen 4 Constraints:**
   - Remember that the DGX Spark `matrix` gate allows max 4 concurrent background requests (`MATRIX_GPU_GATE_MAX_BACKGROUND=4`). Do not spawn more than 4 parallel `@spark-local` subagents.
   - Never rely on Qwen 4 alone for arithmetic or totals verification; always verify numeric sums via deterministic Python code.
