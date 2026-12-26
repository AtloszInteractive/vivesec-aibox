"""E71 V1 acceptance client. No model dependencies or local output files."""
import argparse
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
import video_score


class EvaluationError(Exception):
    pass


def load_queries(path):
    # The checked-in format has one complete object per line. Inspect only the
    # holdout flag before parsing a row; never decode held-out query objects.
    rows = []
    marker = re.compile(r'"holdout"\s*:\s*(true|false)\s*[,}]')
    with open(path, encoding="utf-8") as source:
        for line in source:
            stripped = line.strip()
            if stripped in ("", "[", "]"):
                continue
            matches = list(marker.finditer(line))
            if len(matches) != 1:
                raise EvaluationError("Invalid query file format")
            if matches[0].group(1) == "true":
                continue
            row = json.loads(stripped.rstrip(","))
            if row.get("holdout") is not False:
                raise EvaluationError("Invalid query flag")
            rows.append(row)
    if len(rows) != 27 or sum(bool(row["spans"]) for row in rows) != 20:
        raise EvaluationError("Unexpected non-holdout query counts")
    names = set()
    for row in rows:
        if not isinstance(row["hu"], str) or not 1 <= len(row["hu"]) <= 300:
            raise EvaluationError("Invalid query")
        for name, start, end in row["spans"]:
            if (not isinstance(name, str) or Path(name).name != name or
                    "/" in name or "\\" in name or name in (".", "..") or
                    not isinstance(start, (int, float)) or
                    not isinstance(end, (int, float)) or
                    not math.isfinite(start) or not math.isfinite(end) or
                    start < 0 or end < start):
                raise EvaluationError("Invalid labelled span")
            names.add(name)
    if len(names) != 11:
        raise EvaluationError("Expected 11 visual samples")
    return rows, sorted(names)


class API:
    def __init__(self, base, key, timeout):
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname or
                url.username is not None or url.password is not None or
                url.path not in ("", "/") or url.query or url.fragment):
            raise EvaluationError("Service URL must be an HTTP(S) origin")
        self.url, self.key, self.timeout = url, key, timeout

    def request(self, method, path, body=None, headers=None, file=None):
        connection_class = (http.client.HTTPSConnection if self.url.scheme == "https"
                            else http.client.HTTPConnection)
        connection = connection_class(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            extra = {"X-Video-Key": self.key}
            extra.update(headers or {})
            if file is not None:
                # Open once and use fstat on the open handle, not a second path lookup.
                with open(file, "rb") as stream:
                    size = os.fstat(stream.fileno()).st_size
                    connection.putrequest(method, path)
                    for name, value in {**extra, "Content-Length": str(size)}.items():
                        connection.putheader(name, value)
                    connection.endheaders()
                    remaining = size
                    while remaining:
                        chunk = stream.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise EvaluationError("Sample changed during upload")
                        connection.send(chunk)
                        remaining -= len(chunk)
                    response = connection.getresponse()
            else:
                data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
                if data is not None:
                    extra["Content-Type"] = "application/json"
                connection.request(method, path, body=data, headers=extra)
                response = connection.getresponse()
            status = response.status
            data = response.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                raise EvaluationError("Service response too large")
            if not 200 <= status < 300:
                raise EvaluationError("Service returned HTTP " + str(status))
            return json.loads(data)
        finally:
            connection.close()


def search(api, ids, query):
    result = api.request("POST", "/search", {
        "video_ids": ids, "query": query, "sources": ["image"], "top": 5})
    if result.get("searched") != len(ids) or result.get("skipped") != []:
        raise EvaluationError("Search did not include every requested video")
    hits = result["image"]
    if not isinstance(hits, list) or len(hits) > 5:
        raise EvaluationError("Invalid search response")
    parsed = []
    for hit in hits:
        at = hit["at"]
        if (hit["video_id"] not in ids or not isinstance(at, (int, float)) or
                not math.isfinite(at)):
            raise EvaluationError("Invalid search hit")
        parsed.append((hit["video_id"], hit["start"], hit["end"], hit["score"], at))
    return parsed


def wait_ready(api, video_id, timeout, interval, probe_ids, probe_query, latencies):
    deadline = time.monotonic() + timeout
    path = "/videos/" + video_id
    probed = False
    while True:
        status = api.request("GET", path)
        state = status["state"]
        if state == "ready":
            if status.get("stale") is not False:
                raise EvaluationError("Video is stale or status is incomplete")
            return status
        if state == "failed":
            reason = status.get("reason")
            if reason not in ("not_a_video", "no_video_stream", "too_long", "too_many_pixels",
                              "timeout", "crashed", "no_space", "internal"):
                reason = "unknown"
            raise EvaluationError("Video analysis failed: " + reason)
        if state not in ("queued", "analyzing"):
            raise EvaluationError("Invalid video state")
        if state == "analyzing" and probe_ids and not probed:
            before = time.monotonic()
            search(api, probe_ids, probe_query)
            elapsed = time.monotonic() - before
            # Count only a request bracketed by observed active states.
            after = api.request("GET", path)
            if after["state"] == "analyzing":
                latencies.append(elapsed)
            probed = True
        if time.monotonic() >= deadline:
            raise EvaluationError("Video analysis timed out")
        time.sleep(min(interval, max(0, deadline - time.monotonic())))


def evaluate(api, queries, names, visual_dir, speech_files, timeout, interval):
    # Fail before uploading anything when an input is absent. References are kept
    # only in memory and never included in the report.
    for name in names:
        if not (visual_dir / name).is_file():
            raise EvaluationError("Visual sample missing")
    references = []
    for path in speech_files:
        if not path.is_file():
            raise EvaluationError("Speech sample missing")
        references.append(path.with_suffix(".txt").read_text(encoding="utf-8"))
    created = []
    ids_by_name = {}
    latencies = []

    def upload(path, transcript):
        video_id = secrets.token_hex(16)
        # A lost response can still mean an accepted upload. Track it for cleanup.
        created.append(video_id)
        try:
            result = api.request("PUT", "/videos/" + video_id, file=path, headers={
                "X-Video-Transcript": "on" if transcript else "off",
                "X-Video-Language": "hu" if transcript else "auto"})
        except EvaluationError as exc:
            if str(exc) == "Service returned HTTP 409":
                created.pop()  # Never delete a pre-existing colliding ID.
            raise
        if result.get("id") != video_id or result.get("state") != "queued":
            raise EvaluationError("Invalid upload response")
        return video_id

    try:
        visual_start = time.monotonic()
        for name in names:
            video_id = upload(visual_dir / name, False)
            wait_ready(api, video_id, timeout, interval, list(ids_by_name.values()),
                       queries[0]["hu"], latencies)
            ids_by_name[name] = video_id
        visual_seconds = time.monotonic() - visual_start

        ranks, negative_returned = [], 0
        for query in queries:
            hits = search(api, list(ids_by_name.values()), query["hu"])
            if query["spans"]:
                truths = [(ids_by_name[name], start, end) for name, start, end in query["spans"]]
                ranks.append(video_score.first_rank(hits, truths, 5))
            else:
                negative_returned += bool(hits)
        summary = video_score.summarize(ranks, top=5)

        errors = reference_words = 0
        speech_start = time.monotonic()
        for path, reference in zip(speech_files, references):
            video_id = upload(path, True)
            status = wait_ready(api, video_id, timeout, interval, [], "", latencies)
            if status.get("transcript") not in ("ready", "none"):
                raise EvaluationError("Speech transcript unavailable")
            transcript = api.request("GET", "/videos/" + video_id + "/transcript")
            hypothesis = " ".join(segment["text"] for segment in transcript["segments"])
            clip_errors, clip_words = video_score.word_errors(reference, hypothesis)
            errors += clip_errors
            reference_words += clip_words
        speech_seconds = time.monotonic() - speech_start
        return {
            "visual": {"videos": len(names), "queries": len(queries),
                       "answerable": summary["queries"], "top5_hits": summary["hits"],
                       "top5_rate": summary["rate"],
                       "negative_queries": len(queries) - len(ranks),
                       "negative_queries_with_results": negative_returned,
                       "at_least_18_of_20": summary["hits"] >= 18},
            "speech": {"clips": len(speech_files), "word_errors": errors,
                       "reference_words": reference_words,
                       "wer": errors / reference_words if reference_words else None,
                       "v0_baseline_errors": 10, "v0_baseline_words": 256,
                       "at_most_v0_wer": (errors * 256 <= 10 * reference_words
                                           if reference_words else None)},
            "timings": {"visual_wall_seconds": round(visual_seconds, 6),
                        "visual_at_most_641_seconds": visual_seconds <= 641,
                        "speech_wall_seconds": round(speech_seconds, 6),
                        "active_search_samples": len(latencies),
                        "active_search_max_seconds": round(max(latencies), 6) if latencies else None,
                        "active_search_all_at_most_3_seconds":
                            all(value <= 3 for value in latencies) if latencies else None}}
    finally:
        cleanup_failed = False
        for video_id in created:
            try:
                result = api.request("DELETE", "/videos/" + video_id)
                if result.get("deleted") is not True:
                    cleanup_failed = True
            except Exception:
                cleanup_failed = True
        if cleanup_failed:
            # No IDs or service response bodies in logs.
            print("Warning: cleanup incomplete; check service storage.", file=sys.stderr)
            raise EvaluationError("Cleanup incomplete")


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can echo paths or other caller-supplied arguments.
        self.exit(2, "Invalid command-line arguments; use --help.\n")


def main(argv=None):
    parser = SafeParser(description="Run E71 acceptance against an existing service.")
    parser.add_argument("--url", help="Service HTTP(S) origin (or ACCEPTANCE_URL)")
    parser.add_argument("--visual-dir", type=Path, help="Or ACCEPTANCE_VISUAL_DIR")
    parser.add_argument("--speech", type=Path, action="append",
                        help="Hungarian video, with same-stem .txt reference; repeat")
    parser.add_argument("--poll-seconds", type=float, default=2)
    parser.add_argument("--analysis-timeout", type=float, default=7500)
    parser.add_argument("--request-timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if any(not math.isfinite(value) or value <= 0 for value in
               (args.poll_seconds, args.analysis_timeout, args.request_timeout)):
            raise EvaluationError("Timeouts and polling interval must be positive")
        key = os.environ.get("VIDEO_KEY")
        if not key:
            raise EvaluationError("VIDEO_KEY is required")
        url = args.url or os.environ.get("ACCEPTANCE_URL")
        visual_dir = args.visual_dir
        if visual_dir is None and os.environ.get("ACCEPTANCE_VISUAL_DIR"):
            visual_dir = Path(os.environ["ACCEPTANCE_VISUAL_DIR"])
        speech = args.speech
        if speech is None:
            speech_paths = json.loads(os.environ.get("ACCEPTANCE_SPEECH_JSON", "[]"))
            if not isinstance(speech_paths, list) or not all(
                    isinstance(item, str) and item for item in speech_paths):
                raise EvaluationError("Invalid speech list")
            speech = [Path(item) for item in speech_paths]
        if not url or visual_dir is None or not speech:
            raise EvaluationError("Service URL and sample paths are required")
        queries, names = load_queries(Path(__file__).with_name("sample_queries.json"))
        api = API(url, key, args.request_timeout)
        report = evaluate(api, queries, names, visual_dir, speech,
                          args.analysis_timeout, args.poll_seconds)
        print(json.dumps(report, ensure_ascii=True, sort_keys=True))
        return 0
    except EvaluationError as exc:
        print("Evaluation failed: %s" % exc, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print("Evaluation failed: %s" % type(exc).__name__, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Evaluation interrupted.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
