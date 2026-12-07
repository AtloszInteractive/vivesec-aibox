#!/usr/bin/env python3
"""Measure what the GPU gate does to a user's chat while other work holds the GPU (P5).

    python3 measure.py --gate http://127.0.0.1:8094 --ollama http://127.0.0.1:11435 --out result.json

Runs on the box, next to whatever already uses the model (e.g. a graph extraction through the adapter's
broker). For each load it plays chat turns of two calls in a row (an answer, then a title, as the adapter
does) twice: once through the gate with X-GPU-Class: chat, once straight to the Ollama, as an adapter without
the gate would. The extra load is an agent-like loop of task calls (through the gate as task, or straight).
It reports the time to the first token of each call and the whole turn. Then the embedding latency: straight
to the Ollama (what the RAG does) and through the gate, while a generation runs.

With --users 1,2,4 (P9) it only measures that many users asking at the same moment through the gate, each
with a RAG-like context of its own: time to the first token, whole answer, tokens per second per user and
in total.

It sends the box's num_ctx, so the model is not reloaded. Results depend on the model, the prompts and the
load running at the same time; repeat it before drawing a conclusion.
"""
import argparse
import json
import random
import statistics
import sys
import threading
import time
import urllib.request

ANSWER = ("Summarise in four sentences what a records officer should check before archiving a signed "
          "contract, and why.")
TITLE = "Give a title of at most five words for a conversation about archiving signed contracts."
TASK = ("Write a structured report of about 400 words on the risks of keeping supplier contracts in shared "
        "folders, with headings and a short conclusion.")


def call(base, model, prompt, num_predict, num_ctx, gpu_class=None, timeout=900):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "stream": True,
                       "think": False, "options": {"num_ctx": num_ctx, "num_predict": num_predict,
                                                   "temperature": 0}}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if gpu_class:
        headers["X-GPU-Class"] = gpu_class
    started = time.monotonic()
    first = None
    request = urllib.request.Request(base + "/api/chat", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for line in response:
            if not line.strip():
                continue
            chunk = json.loads(line)
            if first is None and (chunk.get("message", {}).get("content") or chunk.get("done")):
                first = time.monotonic() - started
            if chunk.get("done"):
                break
    return first, time.monotonic() - started


def embed(base, model, gpu_class=None):
    body = json.dumps({"model": model, "input": "Archiving signed supplier contracts: retention and access."})
    headers = {"Content-Type": "application/json"}
    if gpu_class:
        headers["X-GPU-Class"] = gpu_class
    started = time.monotonic()
    request = urllib.request.Request(base + "/api/embed", data=body.encode("utf-8"), headers=headers,
                                     method="POST")
    with urllib.request.urlopen(request, timeout=900) as response:
        response.read()
    return time.monotonic() - started


class TaskLoop(threading.Thread):
    """An agent working through its steps: one task call after the other."""

    def __init__(self, base, gpu_class, args):
        super().__init__(daemon=True)
        self.base, self.gpu_class, self.args = base, gpu_class, args
        self.stop = threading.Event()
        self.calls = []

    def run(self):
        while not self.stop.is_set():
            try:
                self.calls.append(call(self.base, self.args.model, TASK, self.args.task_tokens, self.args.num_ctx,
                                       self.gpu_class))
            except OSError as e:
                self.calls.append(("error", str(e)))
                time.sleep(2)


def summary(values):
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return None
    ordered = sorted(values)
    return {"n": len(values), "median": round(statistics.median(values), 2),
            "p90": round(ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))], 2),
            "max": round(max(values), 2), "mean": round(statistics.mean(values), 2)}


def gate_health(gate):
    with urllib.request.urlopen(gate + "/health", timeout=5) as response:
        return json.load(response)


def chat_turns(base, gpu_class, args, rng):
    turns = []
    for _ in range(args.turns):
        time.sleep(rng.uniform(args.gap_min, args.gap_max))
        started = time.monotonic()
        try:
            first_answer, answer = call(base, args.model, ANSWER, args.answer_tokens, args.num_ctx, gpu_class)
            first_title, title = call(base, args.model, TITLE, 16, args.num_ctx, gpu_class)
        except OSError as e:
            turns.append({"error": str(e)})
            continue
        turns.append({"answer_first": first_answer, "answer": answer, "title_first": first_title,
                      "title": title, "turn": time.monotonic() - started})
        print("  turn %.1fs (answer first token %.1fs, title first token %.1fs)"
              % (turns[-1]["turn"], first_answer, first_title), flush=True)
    return turns


def scenario(name, args, rng, gated, with_tasks):
    base = args.gate if gated else args.ollama
    print("%s: %s, %s" % (name, "gate" if gated else "direct", "graph + agent tasks" if with_tasks else "graph"),
          flush=True)
    before = gate_health(args.gate)
    loop = None
    if with_tasks:
        loop = TaskLoop(base, "task" if gated else None, args)
        loop.start()
        time.sleep(args.task_lead)
    turns = chat_turns(base, "chat" if gated else None, args, rng)
    if loop:
        loop.stop.set()
        loop.join()
    after = gate_health(args.gate)
    ok = [t for t in turns if "error" not in t]
    result = {"name": name, "gated": gated, "tasks": with_tasks,
              "errors": len(turns) - len(ok),
              "answer_first": summary([t["answer_first"] for t in ok]),
              "title_first": summary([t["title_first"] for t in ok]),
              "turn": summary([t["turn"] for t in ok]),
              "gate_delta": {c: {k: round(after["classes"][c][k] - before["classes"][c][k], 2)
                                 for k in ("calls", "forced", "wait_total")}
                             for c in after["classes"]}}
    if loop:
        done = [c for c in loop.calls if c[0] != "error"]
        result["task_calls"] = {"n": len(done), "run": summary([c[1] for c in done]),
                                "errors": len(loop.calls) - len(done)}
    return result


CONTEXT = ("Clause {n}. The supplier keeps the signed contract and every amendment for eight years after the "
           "last delivery; the records officer of department {d} checks the signatures, the stamp, the date of "
           "registration and the retention class before the file goes to the archive. ")


def user_call(base, args, user, round_no):
    """One user's chat answer with a RAG-like context of its own (no shared prefix, so no prompt cache):
    time to the first token, whole call, generated tokens and the model's own generation speed."""
    context = "".join(CONTEXT.format(n=i, d="%d-%d-%d-%d" % (args.seed, user, round_no, i))
                      for i in range(args.context_clauses))
    prompt = "Context:\n%s\nUser %d asks: %s" % (context, user, ANSWER)
    body = json.dumps({"model": args.model, "messages": [{"role": "user", "content": prompt}], "stream": True,
                       "think": False, "options": {"num_ctx": args.num_ctx, "num_predict": args.answer_tokens,
                                                   "temperature": 0}}).encode("utf-8")
    request = urllib.request.Request(base + "/api/chat", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-GPU-Class": "chat"})
    started = time.monotonic()
    first, final = None, {}
    with urllib.request.urlopen(request, timeout=900) as response:
        for line in response:
            if not line.strip():
                continue
            chunk = json.loads(line)
            if first is None and (chunk.get("message", {}).get("content") or chunk.get("done")):
                first = time.monotonic() - started
            if chunk.get("done"):
                final = chunk
                break
    tokens = final.get("eval_count", 0)
    seconds = final.get("eval_duration", 0) / 1e9
    return {"first": first, "whole": time.monotonic() - started, "tokens": tokens,
            "prompt_tokens": final.get("prompt_eval_count", 0),
            "tok_s": tokens / seconds if seconds else None}


def users(args):
    """N users asking at the same moment, for each N of --users, --rounds times; with --task-load K, K agent
    loops keep task calls running through the gate meanwhile."""
    results = []
    loops = [TaskLoop(args.gate, "task", args) for _ in range(args.task_load)]
    for loop in loops:
        loop.start()
    if loops:
        time.sleep(args.task_lead)
    for count in [int(n) for n in args.users.split(",")]:
        calls, walls, errors = [], [], 0
        for round_no in range(args.rounds):
            done = []

            def ask(user):
                try:
                    done.append(user_call(args.gate, args, user, round_no))
                except OSError as e:
                    done.append({"error": str(e)})

            threads = [threading.Thread(target=ask, args=(user,)) for user in range(count)]
            started = time.monotonic()
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            walls.append(time.monotonic() - started)
            errors += sum(1 for c in done if "error" in c)
            calls += [c for c in done if "error" not in c]
            time.sleep(args.gap_min)
        result = {"users": count, "errors": errors, "first": summary([c["first"] for c in calls]),
                  "whole": summary([c["whole"] for c in calls]), "tok_s_each": summary([c["tok_s"] for c in calls]),
                  "prompt_tokens": summary([c["prompt_tokens"] for c in calls]),
                  "round": summary(walls),
                  "tok_s_total": round(sum(c["tokens"] for c in calls) / sum(walls), 1) if walls else None,
                  "gate": gate_health(args.gate)}
        print(json.dumps({k: v for k, v in result.items() if k != "gate"}), flush=True)
        results.append(result)
    for loop in loops:
        loop.stop.set()
    for loop in loops:
        loop.join()
    if loops:
        done = [c for loop in loops for c in loop.calls if c[0] != "error"]
        results.append({"task_calls": len(done), "task_run": summary([c[1] for c in done])})
        print(json.dumps(results[-1]), flush=True)
    return results


def embeddings(args):
    stop = threading.Event()

    def generate():
        while not stop.is_set():
            call(args.ollama, args.model, TASK, args.task_tokens, args.num_ctx)

    worker = threading.Thread(target=generate, daemon=True)
    worker.start()
    time.sleep(5)
    direct, gated = [], []
    for _ in range(args.embeds):
        direct.append(embed(args.ollama, args.embed_model))
        time.sleep(1)
        gated.append(embed(args.gate, args.embed_model, "chat"))
        time.sleep(1)
    stop.set()
    worker.join()
    return {"direct": summary(direct), "gate_chat": summary(gated)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gate", default="http://127.0.0.1:8094")
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--model", default="qwen3.6:35b")
    parser.add_argument("--embed-model", default="bge-m3")
    parser.add_argument("--num-ctx", type=int, default=65536)
    parser.add_argument("--turns", type=int, default=8)
    parser.add_argument("--gap-min", type=float, default=6.0)
    parser.add_argument("--gap-max", type=float, default=14.0)
    parser.add_argument("--answer-tokens", type=int, default=160)
    parser.add_argument("--task-tokens", type=int, default=600)
    parser.add_argument("--task-lead", type=float, default=5.0)
    parser.add_argument("--embeds", type=int, default=6)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--users", help="P9: only measure N users asking at once through the gate, e.g. 1,2,4")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--task-load", type=int, default=0, help="with --users: agent loops running meanwhile")
    parser.add_argument("--context-clauses", type=int, default=60, help="about 60 tokens each")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    rng = random.Random(args.seed)
    started = time.time()
    if args.users:
        report = {"started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)),
                  "minutes": round((time.time() - started) / 60, 1), "settings": vars(args), "users": users(args)}
        report["minutes"] = round((time.time() - started) / 60, 1)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2)
        return 0
    results = []
    for with_tasks in (False, True):
        for gated in (False, True):
            name = "%s-%s" % ("tasks" if with_tasks else "graph", "gate" if gated else "direct")
            results.append(scenario(name, args, rng, gated, with_tasks))
            print(json.dumps(results[-1]), flush=True)
    report = {"started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)),
              "minutes": round((time.time() - started) / 60, 1), "settings": vars(args),
              "scenarios": results, "embeddings": embeddings(args)}
    print(json.dumps(report["embeddings"]), flush=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
