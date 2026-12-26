"""Chat latency through the GPU gate: chat_latency.py GATE LABEL [calls]

The same short chat call several times, to compare an idle box with one that is
analysing a video. Prints the time to the first token and the total, in seconds.
"""
import json
import statistics
import sys
import time
import urllib.request

GATE, LABEL = sys.argv[1].rstrip("/"), sys.argv[2]
CALLS = int(sys.argv[3]) if len(sys.argv) > 3 else 6
first, total = [], []
for number in range(CALLS + 1):
    body = {"model": "qwen4:35b-a3b", "stream": True, "temperature": 0, "seed": 4242,
            "max_tokens": 200, "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": "Sorolj fel tíz magyar várost, mindegyikhez "
                                                     "egy rövid mondattal. Kérés: %d." % number}]}
    request = urllib.request.Request(GATE + "/v1/chat/completions",
                                     data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-GPU-Class": "chat"})
    begin, started = time.monotonic(), None
    with urllib.request.urlopen(request, timeout=300) as reply:
        for line in reply:
            if started is None and b'"content":"' in line.replace(b'": "', b'":"') \
                    and b'"content":""' not in line.replace(b'": "', b'":"'):
                started = time.monotonic() - begin
    # The first call may load the model and is not counted.
    if number:
        first.append(started or 0.0)
        total.append(time.monotonic() - begin)
print("%s: first token median %.2f s (max %.2f), whole reply median %.2f s (max %.2f), %d calls" % (
    LABEL, statistics.median(first), max(first), statistics.median(total), max(total), CALLS))
