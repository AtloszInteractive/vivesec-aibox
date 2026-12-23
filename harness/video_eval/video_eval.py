"""Measurement of the video analysis models (E71 V0). Runs in the image of the Dockerfile
beside it, on the CPU of the Spark; `translate` alone runs on the host (stdlib).

    fetch                      download the model weights into /models (needs the network)
    visual  VIDEOS OUT         frames, detection, embeddings, time per step
    search  OUT QUERIES        the labelled queries against the stored embeddings
    speech  VIDEOS OUT         transcripts and, with a <name>.txt beside the video, the WER
    translate QUERIES GATE     add an English translation by the box's own model (`hu_en`)

QUERIES is a JSON list; `spans` lists every right answer, an empty list means none exists:
    [{"id": "q1", "hu": "fehér furgon", "en": "white van",
      "spans": [["kapu.mp4", 12.0, 18.5]], "holdout": false}]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import video_score as score

EMBEDDERS = {"base": "google/siglip2-base-patch16-256",
             "so400m": "google/siglip2-so400m-patch14-384"}
WHISPERS = {"turbo": "large-v3-turbo", "large": "large-v3"}
DETECTORS = ("nano", "small", "medium")
VIDEO_TYPES = (".mp4", ".mov", ".avi", ".mkv", ".webm")
MERGE_GAP = 5.0
TOLERANCE = 5.0
MIN_CROP = 24
DUPLICATE = 0.98


def log(message):
    sys.stderr.write(message + "\n")


def videos_in(folder):
    return [os.path.join(folder, name) for name in sorted(os.listdir(folder))
            if name.lower().endswith(VIDEO_TYPES)]


def last_packet_time(path):
    """The length of a file whose header has none (a WebM recorded by a browser)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=pts_time",
                          "-of", "csv=p=0", path], check=True, capture_output=True, text=True).stdout
    times = [item.strip(",") for item in out.split()]
    return max((float(item) for item in times if item and item != "N/A"), default=0.0)


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
         "-of", "json", path], check=True, capture_output=True, text=True).stdout
    info = json.loads(out)
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    seconds = float((info.get("format") or {}).get("duration") or 0)
    return {"seconds": seconds or last_packet_time(path), "codec": video.get("codec_name"), "width": video.get("width"),
            "height": video.get("height"),
            "audio": any(s.get("codec_type") == "audio" for s in streams)}


def write_json(path, value):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)


# -- models ---------------------------------------------------------------------
def load_detector(size):
    import rfdetr
    return getattr(rfdetr, "RFDETR" + size.capitalize())()


def coco_names():
    try:
        from rfdetr.assets.coco_classes import COCO_CLASSES
    except ImportError:
        from rfdetr.util.coco_classes import COCO_CLASSES
    return COCO_CLASSES if isinstance(COCO_CLASSES, dict) else dict(enumerate(COCO_CLASSES))


class Embedder:
    def __init__(self, name):
        import torch
        from transformers import AutoModel, AutoProcessor
        self.torch = torch
        self.model = AutoModel.from_pretrained(EMBEDDERS[name]).eval()
        self.processor = AutoProcessor.from_pretrained(EMBEDDERS[name])

    def _unit(self, features):
        features = getattr(features, "pooler_output", features)
        return (features / features.norm(dim=-1, keepdim=True)).float().numpy()

    def images(self, images, batch=8):
        import numpy as np
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(images), batch):
                inputs = self.processor(images=images[i:i + batch], return_tensors="pt")
                out.append(self._unit(self.model.get_image_features(**inputs)))
        return np.concatenate(out)

    def text(self, text):
        # The model was trained on lower-case text padded to 64 tokens.
        inputs = self.processor(text=[text.lower()], padding="max_length", max_length=64,
                                truncation=True, return_tensors="pt")
        with self.torch.inference_mode():
            return self._unit(self.model.get_text_features(**inputs))[0]


def set_threads(count):
    import torch
    torch.set_num_threads(count)


def cmd_fetch(_args):
    from faster_whisper import WhisperModel
    for size in DETECTORS:
        load_detector(size)
        log("detector %s ready" % size)
    for name in EMBEDDERS:
        Embedder(name)
        log("embedder %s ready" % name)
    for name in WHISPERS.values():
        WhisperModel(name, device="cpu", compute_type="int8")
        log("whisper %s ready" % name)


# -- visual ---------------------------------------------------------------------
def crop_of(image, box):
    x0, y0, x1, y1 = (float(v) for v in box)
    if min(x1 - x0, y1 - y0) < MIN_CROP:
        return None
    dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.15
    return image.crop((max(0, int(x0 - dx)), max(0, int(y0 - dy)),
                       min(image.width, int(x1 + dx)), min(image.height, int(y1 + dy))))


def cmd_visual(args):
    import numpy as np
    from PIL import Image
    set_threads(args.threads)
    names = coco_names()
    detector = load_detector(args.detector)
    embedder = Embedder(args.embedder)
    tag = "%s_%s_fps%g" % (args.detector, args.embedder, args.fps)
    report = []
    for path in videos_in(args.videos):
        name, info = os.path.basename(path), probe(path)
        with tempfile.TemporaryDirectory() as tmp:
            begin = time.monotonic()
            subprocess.run(["ffmpeg", "-v", "error", "-threads", str(args.threads), "-i", path,
                            "-vf", "fps=%g" % args.fps, "-q:v", "3", os.path.join(tmp, "%06d.jpg")],
                           check=True)
            decoded = time.monotonic()
            images = []
            for frame in sorted(os.listdir(tmp)):
                with Image.open(os.path.join(tmp, frame)) as image:
                    images.append(image.convert("RGB"))
        objects, crops, owners = [], [], []
        for index, image in enumerate(images):
            found = detector.predict(image, threshold=args.threshold)
            for box, label, sure in zip(found.xyxy, found.class_id, found.confidence):
                objects.append({"t": index / args.fps, "label": names.get(int(label), str(label)),
                                "score": round(float(sure), 3),
                                "box": [round(float(v)) for v in box]})
                crop = crop_of(image, box)
                if crop is not None:
                    crops.append(crop)
                    owners.append(index / args.fps)
        detected = time.monotonic()
        frame_vectors = embedder.images(images)
        framed = time.monotonic()
        crop_vectors = (embedder.images(crops) if crops
                        else np.zeros((0, frame_vectors.shape[1]), dtype="float32"))
        cropped = time.monotonic()
        near = np.sum(frame_vectors[1:] * frame_vectors[:-1], axis=1) > DUPLICATE
        os.makedirs(os.path.join(args.out, tag), exist_ok=True)
        np.savez(os.path.join(args.out, tag, name + ".npz"), frames=frame_vectors,
                 frame_t=np.arange(len(images)) / args.fps, crops=crop_vectors,
                 crop_t=np.array(owners, dtype="float64"))
        write_json(os.path.join(args.out, tag, name + ".objects.json"), objects)
        counts = {}
        for item in objects:
            counts[item["label"]] = counts.get(item["label"], 0) + 1
        row = {"video": name, **info, "frames": len(images), "crops": len(crops),
               "near_duplicates": int(near.sum()), "labels": counts,
               "sec": {"decode": round(decoded - begin, 1), "detect": round(detected - decoded, 1),
                       "embed_frames": round(framed - detected, 1),
                       "embed_crops": round(cropped - framed, 1),
                       "total": round(cropped - begin, 1)}}
        row["realtime"] = round((cropped - begin) / info["seconds"], 3) if info["seconds"] else None
        log(json.dumps(row, ensure_ascii=False))
        report.append(row)
    write_json(os.path.join(args.out, tag, "visual_report.json"),
               {"threads": args.threads, "threshold": args.threshold, "videos": report})


def cmd_search(args):
    import numpy as np
    with open(args.queries, encoding="utf-8") as f:
        queries = json.load(f)
    if not args.holdout:
        queries = [q for q in queries if not q.get("holdout")]
    embedder = Embedder(args.embedder)
    index = {}
    for name in sorted(os.listdir(args.out)):
        if name.endswith(".npz"):
            with np.load(os.path.join(args.out, name)) as data:
                index[name[:-4]] = {key: data[key] for key in data.files}
    known = set(index)
    for query in queries:
        missing = {span[0] for span in query["spans"]} - known
        if missing:
            raise SystemExit("query %s names a video that was not analysed: %s"
                             % (query["id"], ", ".join(sorted(missing))))
    summary, details = {}, []
    for language in ("hu", "en", "hu_en"):
        asked = [q for q in queries if q.get(language)]
        for source in ("frames", "crops", "both"):
            ranks, positive, negative = [], [], []
            for query in asked:
                vector = embedder.text(query[language])
                hits = []
                for video, data in index.items():
                    for kind in ("frames", "crops"):
                        if source in (kind, "both"):
                            hits += [(video, float(t), float(s)) for t, s in
                                     zip(data[kind[:-1] + "_t"], data[kind] @ vector)]
                # Every moment has some score: only the strongest ones compete, else merging
                # would join a whole video into one result.
                hits = sorted(hits, key=lambda hit: -hit[2])[:args.candidates]
                results = score.merge_hits(hits, MERGE_GAP)
                best = results[0][3] if results else 0.0
                rank = score.first_rank(results, query["spans"], TOLERANCE)
                (positive if query["spans"] else negative).append(best)
                if query["spans"]:
                    ranks.append(rank)
                details.append({"id": query["id"], "language": language, "source": source,
                                "text": query[language], "rank": rank, "best": round(best, 4),
                                "answerable": bool(query["spans"]),
                                "top": [[r[0], r[4], round(r[3], 4)] for r in results[:5]]})
            if asked:
                summary["%s/%s" % (language, source)] = {
                    **score.summarize(ranks), "separation": score.separation(positive, negative)}
    write_json(os.path.join(args.out, "search_report.json"),
               {"summary": summary, "queries": details})
    print(json.dumps(summary, ensure_ascii=False, indent=1))


# -- speech ---------------------------------------------------------------------
def cmd_speech(args):
    from faster_whisper import WhisperModel
    model = WhisperModel(WHISPERS[args.whisper], device="cpu", compute_type="int8",
                         cpu_threads=args.threads)
    tag = "speech_%s_%s" % (args.whisper, args.language or "auto")
    rows, errors, total = [], 0, 0
    for path in videos_in(args.videos):
        name, info = os.path.basename(path), probe(path)
        row = {"video": name, "seconds": info["seconds"], "audio": info["audio"], "segments": []}
        if info["audio"]:
            begin = time.monotonic()
            segments, meta = model.transcribe(path, language=args.language or None,
                                              vad_filter=True, condition_on_previous_text=False)
            row["segments"] = [{"start": round(s.start, 2), "end": round(s.end, 2),
                                "text": s.text.strip()} for s in segments]
            row.update(sec=round(time.monotonic() - begin, 1), language=meta.language,
                       language_sure=round(meta.language_probability, 3))
            row["realtime"] = round(row["sec"] / info["seconds"], 3) if info["seconds"] else None
        reference = os.path.splitext(path)[0] + ".txt"
        if os.path.exists(reference):
            with open(reference, encoding="utf-8-sig") as f:
                wrong, length = score.word_errors(f.read(),
                                                  " ".join(s["text"] for s in row["segments"]))
            row.update(errors=wrong, words=length,
                       wer=round(wrong / length, 3) if length else None)
            errors, total = errors + wrong, total + length
        log(json.dumps({k: v for k, v in row.items() if k != "segments"}, ensure_ascii=False))
        rows.append(row)
    result = {"threads": args.threads, "errors": errors, "words": total,
              "wer": round(errors / total, 3) if total else None, "videos": rows}
    write_json(os.path.join(args.out, tag + ".json"), result)
    print(json.dumps({k: v for k, v in result.items() if k != "videos"}))


# -- translation (host side) ------------------------------------------------------
def cmd_translate(args):
    with open(args.queries, encoding="utf-8") as f:
        queries = json.load(f)
    for query in queries:
        # The OpenAI form works with the Ollama and with a vLLM behind the gate; each server
        # ignores the other one's switch for thinking.
        body = {"model": args.model, "stream": False, "temperature": 0, "seed": 4242,
                "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
                "messages": [
                    {"role": "system", "content": "Translate the Hungarian image search query to "
                     "a short English image description. Answer with the description only."},
                    {"role": "user", "content": query["hu"]}]}
        request = urllib.request.Request(
            args.gate.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-GPU-Class": "background"})
        with urllib.request.urlopen(request, timeout=300) as reply:
            answer = json.load(reply)["choices"][0]["message"]["content"]
        query["hu_en"] = (answer or "").strip()
        if not query["hu_en"]:
            raise SystemExit("empty translation of query %s" % query["id"])
        log("%s -> %s" % (query["hu"], query["hu_en"]))
    write_json(args.queries, queries)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch").set_defaults(run=cmd_fetch)
    visual = commands.add_parser("visual")
    visual.add_argument("videos")
    visual.add_argument("out")
    visual.add_argument("--detector", choices=DETECTORS, default="small")
    visual.add_argument("--embedder", choices=sorted(EMBEDDERS), default="base")
    visual.add_argument("--fps", type=float, default=1.0)
    visual.add_argument("--threshold", type=float, default=0.4)
    visual.add_argument("--threads", type=int, default=10)
    visual.set_defaults(run=cmd_visual)
    search = commands.add_parser("search")
    search.add_argument("out", help="the <detector>_<embedder>_fps<n> folder of a visual run")
    search.add_argument("queries")
    search.add_argument("--embedder", choices=sorted(EMBEDDERS), default="base")
    search.add_argument("--candidates", type=int, default=50)
    search.add_argument("--holdout", action="store_true", help="score the held-out queries too")
    search.set_defaults(run=cmd_search)
    speech = commands.add_parser("speech")
    speech.add_argument("videos")
    speech.add_argument("out")
    speech.add_argument("--whisper", choices=sorted(WHISPERS), default="turbo")
    speech.add_argument("--language", default="", help="hu, en ...; empty = detected")
    speech.add_argument("--threads", type=int, default=10)
    speech.set_defaults(run=cmd_speech)
    translate = commands.add_parser("translate")
    translate.add_argument("queries")
    translate.add_argument("gate", help="the GPU gate, e.g. http://127.0.0.1:8094")
    translate.add_argument("--model", default="qwen4:35b-a3b")
    translate.set_defaults(run=cmd_translate)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
