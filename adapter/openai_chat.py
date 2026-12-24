"""Translate the adapter's Ollama-shaped chat contract to the OpenAI API."""
import base64
import json
import socket
import time


def request(payload):
    body = {key: payload[key] for key in ("model", "stream") if key in payload}
    body["messages"] = []
    for message in payload["messages"]:
        item = dict(message)
        images = item.pop("images", None)
        if images:
            parts = [{"type": "text", "text": item.get("content") or ""}]
            for image in images:
                raw = base64.b64decode(image, validate=True)
                if raw.startswith(b"\x89PNG\r\n\x1a\n"):
                    media = "image/png"
                elif raw.startswith(b"\xff\xd8\xff"):
                    media = "image/jpeg"
                else:
                    raise ValueError("unsupported image format (expected PNG or JPEG)")
                parts.append({"type": "image_url", "image_url": {
                    "url": "data:%s;base64,%s" % (media, image)}})
            item["content"] = parts
        body["messages"].append(item)
    names = {"num_predict": "max_tokens", "repeat_penalty": "repetition_penalty"}
    for name in ("num_predict", "repeat_penalty", "temperature", "seed", "top_p", "top_k",
                 "min_p", "presence_penalty", "frequency_penalty"):
        if name in payload.get("options", {}):
            body[names.get(name, name)] = payload["options"][name]
    if "think" in payload:
        think = payload["think"]
        body["chat_template_kwargs"] = {"enable_thinking": bool(think)}
        if isinstance(think, str):
            body["reasoning_effort"] = think
    fmt = payload.get("format")
    if fmt == "json":
        body["response_format"] = {"type": "json_object"}
    elif isinstance(fmt, dict):
        body["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "response", "schema": fmt}}
    if body.get("stream"):
        body["stream_options"] = {"include_usage": True}
    return body


def response(payload, duration_ns):
    if payload.get("error") is not None:
        raise RuntimeError("model server error: %s" % payload["error"])
    choices = payload.get("choices") or []
    if not choices:
        raise RuntimeError("model server returned no choices")
    choice = choices[0]
    message = choice.get("message") or {}
    result = {"message": {"content": message.get("content") or "",
                          "thinking": message.get("reasoning") or message.get("reasoning_content") or ""},
              "done_reason": choice.get("finish_reason"), "eval_duration": duration_ns}
    usage = payload.get("usage") or {}
    if "completion_tokens" in usage:
        result["eval_count"] = usage["completion_tokens"]
    if "prompt_tokens" in usage:
        result["prompt_eval_count"] = usage["prompt_tokens"]
    return result


class Stream:
    """Present OpenAI SSE as Ollama NDJSON, retaining usage after finish_reason."""
    def __init__(self, source):
        self.source = source
        self.first_token = None
        self.finish = None
        self.ended = False

    def close(self):
        # Closing a buffered HTTP response can block behind its active read. Shutting
        # down the socket first wakes that read and aborts the upstream generation.
        try:
            sock = self.source.fp.raw._sock
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            socket.close(sock.detach())
        except (AttributeError, OSError, ValueError):
            pass
        self.source.close()

    def readline(self):
        if self.ended:
            return b""
        while True:
            line = self.source.readline()
            if not line:
                if self.finish is None:
                    raise RuntimeError("model stream ended without a finish reason or [DONE]")
                return self._done()
            line = line.strip()
            if not line.startswith(b"data:"):
                return b"\n"
            data = line[5:].strip()
            if data == b"[DONE]":
                return self._done()
            try:
                chunk = json.loads(data)
            except (ValueError, UnicodeDecodeError) as exc:
                raise RuntimeError("invalid model stream event") from exc
            if not isinstance(chunk, dict):
                raise RuntimeError("invalid model stream event")
            if chunk.get("error") is not None:
                raise RuntimeError("model stream error: %s" % chunk["error"])
            choices = chunk.get("choices") or []
            choice = choices[0] if choices else {}
            delta = choice.get("delta") or {}
            content = delta.get("content") or ""
            thinking = delta.get("reasoning") or delta.get("reasoning_content") or ""
            if (content or thinking) and self.first_token is None:
                self.first_token = time.perf_counter_ns()
            if choice.get("finish_reason") is not None:
                self.finish = choice["finish_reason"]
            usage = chunk.get("usage") or {}
            out = {"message": {"content": content, "thinking": thinking}}
            if "completion_tokens" in usage:
                out["eval_count"] = usage["completion_tokens"]
            if "prompt_tokens" in usage:
                out["prompt_eval_count"] = usage["prompt_tokens"]
            return json.dumps(out).encode("utf-8") + b"\n"

    def _done(self):
        self.ended = True
        duration = time.perf_counter_ns() - self.first_token if self.first_token is not None else 0
        return json.dumps({"done": True, "done_reason": self.finish,
                           "eval_duration": duration}).encode("utf-8") + b"\n"