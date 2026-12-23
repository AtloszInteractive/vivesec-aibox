"""VIDEO_* configuration parsing, without importing model dependencies."""
import math
import os
import sys


_NUMBERS = {
    # name: (default, minimum, maximum, type)
    "VIDEO_PORT": (8087, 1, 65535, int),
    "VIDEO_MAX_BYTES": (209715200, 1, 1099511627776, int),
    "VIDEO_MAX_SECONDS": (600, 1, 86400, int),
    "VIDEO_MAX_PIXELS": (8847360, 1, 268435456, int),
    "VIDEO_MAX_QUEUE": (20, 1, 10000, int),
    "VIDEO_THREADS": (10, 1, 256, int),
    "VIDEO_FPS": (1.0, 0.1, 30.0, float),
    "VIDEO_TIMEOUT": (7200, 1, 86400, int),
}


def settings(env=None, log=None):
    env = os.environ if env is None else env
    log = log if log is not None else lambda message: print(message, file=sys.stderr)
    result = {
        "key": env.get("VIDEO_KEY", ""),
        "host": env.get("VIDEO_HOST") or "127.0.0.1",
        "data_dir": env.get("VIDEO_DATA_DIR") or "/data",
    }
    if len(result["key"]) < 32:
        raise ValueError("VIDEO_KEY must contain at least 32 characters")
    for name, (default, low, high, cast) in _NUMBERS.items():
        raw = env.get(name)
        if raw is None:
            value = default
        else:
            try:
                value = cast(raw)
                if not math.isfinite(value) or not low <= value <= high:
                    raise ValueError()
            except (TypeError, ValueError, OverflowError):
                # Do not log request data or environment values.
                log("[video_service] invalid %s; using default" % name)
                value = default
        result[name.removeprefix("VIDEO_").lower()] = value
    return result
