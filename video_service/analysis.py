"""CPU video analysis and the SigLIP text side used by the API process."""
import errno
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
from fractions import Fraction

SIGLIP = "/models/siglip2"
WHISPER = "/models/whisper"
DETECTOR = "/models/rf-detr-small.pth"
SIGLIP_REV = "3f9f96cb90da5dbc758b01813f2f6f1aee24c1ab"
WHISPER_REV = "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"
# Whisper invents sentences for noise. On the sample clips real speech scored -0.11 to -0.32
# (a noisy recording and a phone call included), every invented sentence -0.81.
MIN_SPEECH_LOGPROB = -0.7
DETECTOR_SHA = "d81979a9213a2109345158ce9232668df4c1ae52e9b8db3f2ec0a8cbad959b33"
LABELS = frozenset(("person", "bicycle", "car", "motorcycle", "bus", "truck",
                    "backpack", "handbag", "suitcase", "dog"))
INPUT_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm"]


def index_version(fps):
    return "rfdetr-small-%s_siglip2-%s_whisper-%s_fps-%g" % (
        DETECTOR_SHA, SIGLIP_REV, WHISPER_REV, fps)


class AnalysisError(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _run(args, timeout):
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout, check=True).stdout
    except subprocess.TimeoutExpired as exc:
        raise AnalysisError("timeout") from exc
    except subprocess.CalledProcessError as exc:
        raise AnalysisError("not_a_video") from exc


def probe(path, config):
    args = ["ffprobe", "-v", "error", *INPUT_OPTIONS, "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height",
            "-of", "json", path]
    try:
        info = json.loads(_run(args, config["timeout"]))
        streams = info.get("streams") or []
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
        if video is None:
            raise AnalysisError("no_video_stream")
        width, height = int(video["width"]), int(video["height"])
        if width <= 0 or height <= 0:
            raise AnalysisError("not_a_video")
        if width * height > config["max_pixels"]:
            raise AnalysisError("too_many_pixels")
        return ({"width": width, "height": height,
                 "codec": video.get("codec_name")},
                any(stream.get("codec_type") == "audio" for stream in streams))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise AnalysisError("not_a_video") from exc


def _diagnostic(exc):
    tb = exc.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    valid = r"[A-Za-z_][A-Za-z_0-9]*"
    name = type(exc).__name__
    if len(name) > 80 or not re.fullmatch(valid, name):
        name = "Exception"
    if tb is None:
        return {"type": name, "location": "unknown.unknown:0"}
    module = tb.tb_frame.f_globals.get("__name__", "")
    function = tb.tb_frame.f_code.co_name
    if (not isinstance(module, str) or len(module) > 120 or
            not re.fullmatch(valid + r"(?:\." + valid + r")*", module)):
        module = "unknown"
    if len(function) > 80 or not re.fullmatch(valid, function):
        function = "unknown"
    return {"type": name, "location": "%s.%s:%d" % (module, function, tb.tb_lineno)}


class _Progress:
    def __init__(self, out):
        self.out = out
        self.value = 0
        self.lock = threading.Lock()
        self.write(0)

    def write(self, value):
        with self.lock:
            self.value = max(self.value, min(99, max(0, int(value))))
            path = os.path.join(self.out, "progress.json")
            temporary = path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump({"progress": self.value}, handle)
            os.replace(temporary, path)

    def phase(self, start, end, seconds, total):
        self.write(start + int((end - start) * min(1, max(0, seconds / total))))


def _audio_durations(frame):
    decoded = Fraction(frame.samples, frame.sample_rate)
    if (getattr(frame, "duration", 0) or 0) > 0 and getattr(frame, "time_base", None):
        return decoded, min(decoded, Fraction(frame.duration) * Fraction(frame.time_base))
    return decoded, decoded


def _duration(source, config, progress):
    import av

    limit = Fraction(str(config["max_seconds"]))
    states = {}
    first_pts, last_end = None, None
    with av.open(source, options={"protocol_whitelist": "file",
                                  "format_whitelist": "mov,matroska,webm"}) as container:
        streams = [stream for stream in container.streams if stream.type in ("video", "audio")]
        video_indexes = [stream.index for stream in streams if stream.type == "video"]
        for packet in container.demux(*streams):
            stream = packet.stream
            if not packet.size and stream.type != "audio":
                continue
            state = states.setdefault(stream.index, {"start": None, "end": None,
                                                       "sum": Fraction(0), "decoded": Fraction(0),
                                                       "pending": None, "next": 0})
            time_base = Fraction(packet.time_base) if packet.time_base else None
            duration = (Fraction(packet.duration) * time_base
                        if packet.duration and time_base else Fraction(0))
            timestamp = packet.pts if packet.pts is not None else packet.dts
            pts = Fraction(timestamp) * time_base if timestamp is not None and time_base else None
            if stream.type == "audio":
                try:
                    decoded_frames = packet.decode()
                except av.error.InvalidDataError:
                    decoded_frames = ()
                for frame in decoded_frames:
                    if state["pending"] is not None:
                        state["decoded"] += state["pending"][0]
                    state["pending"] = _audio_durations(frame)
                    if state["decoded"] + state["pending"][1] > limit:
                        raise AnalysisError("too_long")
            if not packet.size:
                continue
            # Codec priming packets can precede the beginning of the media timeline.
            if pts is not None and pts < 0 and pts + duration <= 0:
                continue
            if pts is not None:
                pts = max(Fraction(0), pts)
                end = pts + duration
                state["start"] = pts if state["start"] is None else min(state["start"], pts)
                state["end"] = end if state["end"] is None else max(state["end"], end)
                first_pts = pts if first_pts is None else min(first_pts, pts)
                last_end = end if last_end is None else max(last_end, end)
            state["sum"] += duration
            decoded = state["decoded"] + (state["pending"][1] if state["pending"] else 0)
            elapsed = max(state["sum"], decoded, state["end"] - state["start"]
                          if state["start"] is not None else 0)
            if elapsed > limit or (first_pts is not None and last_end - first_pts > limit):
                raise AnalysisError("too_long")
            if elapsed >= state["next"]:
                progress.phase(0, 25, float(elapsed), float(limit))
                state["next"] = (elapsed // 30 + 1) * 30
    video_states = [states[index] for index in video_indexes if index in states]
    if not video_states:
        raise AnalysisError("not_a_video")
    return float(max(max(max(state["sum"], state["decoded"] +
                             (state["pending"][1] if state["pending"] else 0),
                             state["end"] - state["start"]
                             if state["start"] is not None else 0) for state in states.values()),
                     last_end - first_pts if first_pts is not None else 0, Fraction(1, 1000)))


def crop_of(image, box):
    x0, y0, x1, y1 = (float(value) for value in box)
    if min(x1 - x0, y1 - y0) < 24:
        return None
    dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.15
    return image.crop((max(0, int(x0 - dx)), max(0, int(y0 - dy)),
                       min(image.width, int(x1 + dx)), min(image.height, int(y1 + dy))))


def overlap(first, second):
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1, y1 = min(first[2], second[2]), min(first[3], second[3])
    intersection = max(0, x1 - x0) * max(0, y1 - y0)
    area_a = max(0, first[2] - first[0]) * max(0, first[3] - first[1])
    area_b = max(0, second[2] - second[0]) * max(0, second[3] - second[1])
    union = area_a + area_b - intersection
    return intersection / union if union else 0


def _unit(features):
    features = getattr(features, "pooler_output", features)
    return (features / features.norm(dim=-1, keepdim=True)).float().cpu().numpy()


class TextEncoder:
    def __init__(self, threads):
        import torch
        from transformers import AutoModel, AutoProcessor
        torch.set_num_threads(threads)
        self.torch = torch
        self.model = AutoModel.from_pretrained(SIGLIP, local_files_only=True).eval()
        self.model.vision_model = None
        self.processor = AutoProcessor.from_pretrained(SIGLIP, local_files_only=True)

    def text(self, text):
        inputs = self.processor(text=[text.lower()], padding="max_length", max_length=64,
                                truncation=True, return_tensors="pt")
        with self.torch.inference_mode():
            return _unit(self.model.get_text_features(**inputs))[0]


class ImageEncoder:
    def __init__(self):
        import torch
        from transformers import AutoModel, AutoProcessor
        self.torch = torch
        self.model = AutoModel.from_pretrained(SIGLIP, local_files_only=True).eval()
        self.processor = AutoProcessor.from_pretrained(SIGLIP, local_files_only=True)

    def images(self, images):
        import numpy as np
        vectors = []
        with self.torch.inference_mode():
            for start in range(0, len(images), 8):
                inputs = self.processor(images=images[start:start + 8], return_tensors="pt")
                vectors.append(_unit(self.model.get_image_features(**inputs)))
        return np.concatenate(vectors)


def _names():
    try:
        from rfdetr.assets.coco_classes import COCO_CLASSES
    except ImportError:
        from rfdetr.util.coco_classes import COCO_CLASSES
    return COCO_CLASSES if isinstance(COCO_CLASSES, dict) else dict(enumerate(COCO_CLASSES))


def _extract(source, frames, config, seconds, progress):
    fps = config["fps"]
    max_frames = math.ceil(config["max_seconds"] * fps)
    args = ["ffmpeg", "-v", "error", "-threads", str(config["threads"]), *INPUT_OPTIONS,
            "-i", source, "-vf", "fps=%g" % fps, "-frames:v", str(max_frames + 1),
            "-q:v", "3", "-progress", "pipe:1", "-nostats",
            os.path.join(frames, "%06d.jpg")]
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    failures = []

    def consume():
        try:
            for line in process.stdout:
                if line.startswith(b"out_time_us="):
                    try:
                        elapsed = int(line.partition(b"=")[2]) / 1000000
                    except ValueError:
                        continue
                    progress.phase(25, 50, elapsed, seconds)
        except Exception as exc:
            failures.append(exc)
            process.kill()

    reader = threading.Thread(target=consume, daemon=True)
    reader.start()
    try:
        process.wait(timeout=config["timeout"])
    except subprocess.TimeoutExpired as exc:
        process.kill()
        process.wait()
        raise AnalysisError("timeout") from exc
    finally:
        reader.join()
        process.stdout.close()
    if failures:
        raise failures[0]
    if process.returncode:
        raise AnalysisError("not_a_video")
    if len(os.listdir(frames)) > max_frames:
        raise AnalysisError("too_long")
    progress.write(50)


def _visual(source, out, config, seconds, progress):
    import numpy as np
    import torch
    from PIL import Image
    from rfdetr import RFDETRSmall

    torch.set_num_threads(config["threads"])
    detector = RFDETRSmall(pretrain_weights=DETECTOR)
    encoder = ImageEncoder()
    names = _names()
    fps = config["fps"]
    thumbs = os.path.join(out, "thumbs")
    os.makedirs(thumbs)
    frame_vectors, frame_times, crop_vectors, crop_times = [], [], [], []
    previous = []
    stats = {}
    with tempfile.TemporaryDirectory(prefix="frames-", dir=out) as frames:
        _extract(source, frames, config, seconds, progress)
        paths = sorted(os.listdir(frames))
        if not paths:
            raise AnalysisError("not_a_video")
        next_progress = 0
        for offset in range(0, len(paths), 8):
            batch = []
            for name in paths[offset:offset + 8]:
                with Image.open(os.path.join(frames, name)) as image:
                    if image.width * image.height > config["max_pixels"]:
                        raise AnalysisError("too_many_pixels")
                    batch.append(image.convert("RGB"))
            encoded = encoder.images(batch)
            new_crops, pending_vectors, batch_crops = [], [], []
            for local_index, image in enumerate(batch):
                index = offset + local_index
                at = index / fps
                frame_vectors.append(encoded[local_index])
                frame_times.append(at)
                thumbnail = image.copy()
                thumbnail.thumbnail((640, image.height))
                thumbnail.save(os.path.join(thumbs, "%d.jpg" % index), "JPEG")
                found = detector.predict(image, threshold=0.4)
                counts, current, used = {}, [], set()
                for box, class_id in zip(found.xyxy, found.class_id):
                    label = names.get(int(class_id), str(class_id))
                    if label not in LABELS:
                        continue
                    counts[label] = counts.get(label, 0) + 1
                    box = tuple(float(value) for value in box)
                    crop = crop_of(image, box)
                    if crop is None:
                        continue
                    matches = [(overlap(box, item["box"]), n, item)
                               for n, item in enumerate(previous)
                               if n not in used and item["label"] == label]
                    match = max(matches, default=(0, -1, None), key=lambda row: row[0])
                    row = {"box": box, "label": label, "vector": [None]}
                    current.append(row)
                    if match[0] >= 0.9:
                        used.add(match[1])
                        row["vector"] = match[2]["vector"]
                    else:
                        new_crops.append(crop)
                        pending_vectors.append(row["vector"])
                for row in current:
                    batch_crops.append(row["vector"])
                    crop_times.append(at)
                previous = current
                for label, count in counts.items():
                    stat = stats.setdefault(label, {"label": label, "max_at_once": 0, "spans": []})
                    stat["max_at_once"] = max(stat["max_at_once"], count)
                    if stat["spans"] and at - stat["spans"][-1][1] <= 1 / fps + 1e-8:
                        stat["spans"][-1][1] = at
                    else:
                        stat["spans"].append([at, at])
                if at >= next_progress:
                    progress.phase(50, 90, at, seconds)
                    next_progress = (math.floor(at / 30) + 1) * 30
            if new_crops:
                for target, vector in zip(pending_vectors, encoder.images(new_crops)):
                    target[0] = vector
            crop_vectors.extend(target[0] for target in batch_crops)
    frame_vectors = np.asarray(frame_vectors, dtype="float32")
    crop_vectors = (np.asarray(crop_vectors, dtype="float32") if crop_vectors else
                    np.zeros((0, frame_vectors.shape[1]), dtype="float32"))
    np.savez(os.path.join(out, "vectors.npz"), frame_vectors=frame_vectors,
             frame_times=np.asarray(frame_times), crop_vectors=crop_vectors,
             crop_times=np.asarray(crop_times))
    return len(frame_times), sorted(stats.values(), key=lambda item: item["label"])


def _decode_audio(source, max_seconds, progress=None):
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    audio = io.BytesIO()
    max_samples = int(Fraction(str(max_seconds)) * 16000)
    decoded = Fraction(0)
    next_progress = 0

    def append(output, trim_padding=False):
        remaining = max_samples * 2 - audio.tell()
        if output.samples * 2 > remaining and not trim_padding:
            raise AnalysisError("too_long")
        data = output.to_ndarray().tobytes()
        if len(data) > remaining and not trim_padding:
            raise AnalysisError("too_long")
        audio.write(data[:remaining] if trim_padding else data)

    with av.open(source, options={"protocol_whitelist": "file",
                                  "format_whitelist": "mov,matroska,webm"}) as container:
        pending = None

        def consume(frame, final=False):
            nonlocal decoded, next_progress
            full, effective = _audio_durations(frame)
            decoded += effective if final else full
            if decoded > Fraction(str(max_seconds)):
                raise AnalysisError("too_long")
            frame.pts = None
            trim_padding = final and effective < full
            for output in resampler.resample(frame):
                append(output, trim_padding)
            if progress and decoded >= next_progress:
                progress.phase(90, 93, float(decoded), max_seconds)
                next_progress = (decoded // 30 + 1) * 30
            return trim_padding

        for packet in container.demux(audio=0):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue
            for frame in frames:
                if pending is not None:
                    consume(pending)
                pending = frame
        trim_padding = consume(pending, final=True) if pending is not None else False
        for output in resampler.resample(None):
            append(output, trim_padding)
    return np.frombuffer(audio.getvalue(), dtype="<i2").astype("float32") / 32768


def _transcribe(source, out, config, requested_language, progress, seconds):
    from faster_whisper import WhisperModel

    samples = _decode_audio(source, config["max_seconds"], progress)
    model = WhisperModel(WHISPER, device="cpu", compute_type="int8",
                         cpu_threads=config["threads"], local_files_only=True)
    segments, meta = model.transcribe(samples, language=None if requested_language == "auto"
                                      else requested_language, vad_filter=True,
                                      condition_on_previous_text=False)
    rows = []
    for segment in segments:
        progress.phase(93, 99, segment.end, seconds)
        if segment.text.strip() and segment.avg_logprob >= MIN_SPEECH_LOGPROB:
            rows.append({"start": round(segment.start, 2), "end": round(segment.end, 2),
                         "text": segment.text.strip()})
    return ("ready", meta.language, rows) if rows else ("none", None, [])


def analyse(source, out, config):
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    progress = _Progress(out)
    video, has_audio = probe(source, config)
    video["seconds"] = _duration(source, config, progress)
    progress.write(25)
    thumbs, labels = _visual(source, out, config, video["seconds"], progress)
    progress.write(90)
    transcript, language, segments = "off", None, []
    transcript_diagnostic = None
    if config.get("transcript") == "on":
        transcript = "none"
        if has_audio:
            try:
                transcript, language, segments = _transcribe(source, out, config,
                                                              config.get("language", "auto"),
                                                              progress, video["seconds"])
            except AnalysisError:
                raise
            except Exception as exc:  # Transcription failure must not discard the visual index.
                transcript_diagnostic = _diagnostic(exc)
                transcript, language, segments = "failed", None, []
    progress.write(99)
    result = {"video": video, "transcript": transcript, "language": language, "segments": segments,
              "thumbs": thumbs, "labels": labels, "index_version": index_version(config["fps"])}
    if transcript_diagnostic is not None:
        result["transcript_diagnostic"] = transcript_diagnostic
    return result


def main(argv):
    if len(argv) != 4:
        return 2
    source, out, config = argv[1], argv[2], json.loads(argv[3])
    try:
        result = analyse(source, out, config)
        code = 0
    except AnalysisError as exc:
        result, code = {"error": exc.reason, "diagnostic": _diagnostic(exc)}, 1
    except OSError as exc:
        result, code = {"error": "no_space" if exc.errno == errno.ENOSPC else "internal",
                        "diagnostic": _diagnostic(exc)}, 1
    except Exception as exc:  # The parent must receive a failure without leaking video contents.
        result, code = {"error": "internal", "diagnostic": _diagnostic(exc)}, 1
    if code:
        _report_failure(result["error"], result["diagnostic"])
    try:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False)
    except Exception as exc:
        reason = "no_space" if isinstance(exc, OSError) and exc.errno == errno.ENOSPC else "internal"
        _report_failure(reason, _diagnostic(exc))
        return 1
    return code


def _report_failure(reason, diagnostic):
    allowed = {"no_video_stream", "not_a_video", "too_many_pixels", "too_long",
               "timeout", "no_space", "internal"}
    if reason not in allowed:
        reason = "internal"
    print("VIDEO_FAILURE " + json.dumps({"reason": reason, "diagnostic": diagnostic},
                                         separators=(",", ":")), file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
