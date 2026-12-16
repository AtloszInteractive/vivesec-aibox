"""Stand-in for the ViVeSecBox frame socket, to try the Matrix bootloader (E07).

    sudo python3 sim/matrix_frame_sim.py --boot dist/matrix/boot --vvs-user TESZT-VVS-1

Run it on the box next to the tunnel gateway (it reads the forward key, hence
sudo) and open it through an SSH tunnel: `ssh -L 8199:127.0.0.1:8199 <box>`,
then http://localhost:8199/ (localhost is a secure context, so the bootloader
can check digests).

It serves the bootloader directory with a `frameSocketFetcher` that sends every
request to /__tunnel/<path>, and relays those to the gateway the way the tunnel
front does after a verified client certificate: the forward key,
`X-Matrix-Client-Verify: SUCCESS` and the ViVeSecBox identity headers. Like the
real frame socket it carries only Content-Type and Accept from the page, so a
UI change that relies on another header shows up here. `--vvs-drive` adds the
drive the user is on (the gateway hands it to another app, e.g. the Office AI
of the app switcher, when its adapter lists that drive). Development only.

The Office AI bootloader (P8) loads from the paired adapter instead:

    python sim/matrix_frame_sim.py --boot dist/office/boot --vvs-user demo \
        --adapter https://127.0.0.1:8443 --pki <box pki of sim/box_pairing.py>

relays /__tunnel/<path> to the adapter over mutual TLS with the box
certificate and the VVS-User/VVS-Drive/VVS-Session headers, as the ViVeSecBox
does on /api/v1/ui/*. Like the ViVeSecBox it relays nothing else (404): the
page's /api/v1/status never reaches the adapter there.

`frameSimDrop(ms)` in the browser console takes the channel away for `ms`
milliseconds (a negative value: until the page is reloaded): every call is
refused with "No active ParentFrameSocket", as the ViVeSec page does.
`--drop-after-ms X [--drop-for-ms Y]` does the same X ms after the page loads
(for Y ms, or for good), to reproduce the drop seen on the tile after ~20 s.

The real frame socket does not resolve an HTTP error answer as fetch does: it
rejects the call, and not always with a value the page can read (AH12: a
refused source draft reached the page as "frame transport error").
`--reject-errors body` rejects a 4xx/5xx answer with {status, body: text},
`--reject-errors bare` with nothing at all (the reason is lost); the default
`off` resolves it like fetch. The page asks for an error answer as a 200 with
`vivesec_http_status` (Accept `application/json;vivesec-errors=body`, 54/1), so
with `bare` a refusal of the box still reaches it with its reason; only an
answer that is not JSON is still lost.
"""
import argparse
import base64
import http.client
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FRAME_SOCKET = (
    "<script>(function(){var born=Date.now(),ready=born+%NOT_READY_MS%,down=0,"
    "dropAt=%DROP_AFTER_MS%,dropFor=%DROP_FOR_MS%;"
    # frameSimDrop(ms) from the console: the channel is away for ms (< 0: for good),
    # as the ViVeSec page's channel was once after an app switch (34/5).
    "globalThis.frameSimDrop=function(ms){down=ms<0?Infinity:Date.now()+ms};"
    # --drop-after-ms: the channel breaks that long after the page loads (AG9, the real
    # frame socket's "Closing FrameSock 1 with Nano error 4215") and returns after
    # --drop-for-ms (< 0: never, the page must be reloaded).
    "function dropped(n){return dropAt>=0&&n>=born+dropAt&&(dropFor<0||n<born+dropAt+dropFor)}"
    "globalThis.frameSocketFetcher=function(url,init){var n=Date.now();"
    "if(n<ready||n<down||dropped(n))return Promise.reject(new Error('No active ParentFrameSocket'));"
    # --reject-errors: an HTTP error answer is a rejection, as on the ViVeSecBox (AH12).
    "return fetch('/__tunnel'+url,init).then(function(r){if(r.ok||'%REJECT%'==='off')return r;"
    "return r.text().then(function(t){throw '%REJECT%'==='bare'?undefined:{status:r.status,body:t}})})"
    "}})();</script>"
)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json",
         ".png": "image/png", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json"}
PASSED = ("content-type", "accept")
# What the ViVeSecBox relays of the page to the paired adapter (seen on the tile, 2026-11-29).
PAIRED_RELAYED = "/api/v1/ui/"


def handler_for(args, forward_key, context=None):
    gateway = urllib.parse.urlsplit(args.adapter or args.gateway)
    boot = os.path.realpath(args.boot)
    # Like the real frame socket, the function exists before its channel is up.
    frame_socket = (FRAME_SOCKET.replace("%NOT_READY_MS%", str(args.not_ready_ms))
                    .replace("%DROP_AFTER_MS%", str(args.drop_after_ms))
                    .replace("%DROP_FOR_MS%", str(args.drop_for_ms))
                    .replace("%REJECT%", args.reject_errors))

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *rest):
            sys.stderr.write("[frame-sim] %s\n" % (fmt % rest))

        def _send(self, status, body, content_type, extra=()):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if args.csp and content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", args.csp)
            for name, value in extra:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _static(self):
            rel = urllib.parse.unquote(self.path.split("?", 1)[0]).lstrip("/") or "index.html"
            path = os.path.realpath(os.path.join(boot, rel))
            if not path.startswith(boot + os.sep) or not os.path.isfile(path):
                self._send(404, b"not found", "text/plain")
                return
            with open(path, "rb") as handle:
                body = handle.read()
            if rel == "index.html":
                body = body.replace(b"<head>", b"<head>" + frame_socket.encode(), 1)
            self._send(200, body, TYPES.get(os.path.splitext(path)[1], "application/octet-stream"),
                       [("Cache-Control", "no-store")])

        def _tunnel(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {name: value for name, value in self.headers.items() if name.lower() in PASSED}
            headers.update({"VVS-User": args.vvs_user, "VVS-Session": args.vvs_session})
            if context is None:
                headers.update({"X-Matrix-Forward-Key": forward_key, "X-Matrix-Client-Verify": "SUCCESS",
                                "X-Matrix-Peer": "frame-sim"})
            if args.vvs_drive:
                # Like the ViVeSecBox: the urlsafe base64 of the UTF-8 drive path. Through the
                # tunnel the gateway uses it only for another app (Y2: the Office AI's room).
                headers["VVS-Drive"] = base64.urlsafe_b64encode(args.vvs_drive.encode("utf-8")).decode("ascii")
            # The real tunnel drops the query string of a GET.
            path = self.path[len("/__tunnel"):]
            if context is not None and not path.startswith(PAIRED_RELAYED):
                self._send(404, b"not relayed", "text/plain")
                return
            if self.command == "GET":
                path = path.split("?", 1)[0]
            if context is None:
                upstream = http.client.HTTPConnection(gateway.hostname, gateway.port, timeout=330)
            else:
                upstream = http.client.HTTPSConnection(gateway.hostname, gateway.port, timeout=330,
                                                       context=context)
            try:
                upstream.request(self.command, path, body, headers)
                response = upstream.getresponse()
                data = response.read()
                self._send(response.status, data, response.getheader("Content-Type") or "application/octet-stream")
            except OSError as e:
                self._send(502, str(e).encode(), "text/plain")
            finally:
                upstream.close()

        def do_GET(self):
            (self._tunnel if self.path.startswith("/__tunnel/") else self._static)()

        def do_POST(self):
            if self.path.startswith("/__tunnel/"):
                self._tunnel()
            else:
                self._send(405, b"", "text/plain")

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--boot", required=True, help="dist/matrix/boot (or an unpacked boot zip)")
    parser.add_argument("--gateway", default="http://127.0.0.1:18476")
    parser.add_argument("--forward-key-file", default="/var/lib/vivesec-matrix/secrets/tunnel-forward.key")
    parser.add_argument("--adapter", default="",
                        help="paired adapter TLS URL: relay over mutual TLS instead of the Matrix tunnel")
    parser.add_argument("--pki", default="", help="the box PKI of sim/box_pairing.py (with --adapter)")
    parser.add_argument("--vvs-drive", default="",
                        help="drive path for the VVS-Drive header, e.g. /storage/drives/demo/ (the drive "
                             "the user is on in the ViVeSecBox)")
    parser.add_argument("--vvs-user", required=True)
    parser.add_argument("--vvs-session", default="frame-sim")
    parser.add_argument("--port", type=int, default=8199)
    parser.add_argument("--not-ready-ms", type=int, default=1500,
                        help="the frame socket refuses calls this long after the page loads")
    parser.add_argument("--drop-after-ms", type=int, default=-1,
                        help="the channel breaks this long after the page loads (-1: never), as the "
                             "ViVeSecBox's did after ~20 s (AG9)")
    parser.add_argument("--drop-for-ms", type=int, default=-1,
                        help="with --drop-after-ms: the channel comes back after this long (-1: never)")
    parser.add_argument("--reject-errors", choices=("off", "body", "bare"), default="off",
                        help="an HTTP error answer rejects the call: with {status, body} or with "
                             "nothing (the reason lost), as the ViVeSecBox's frame socket does")
    parser.add_argument("--csp", default="style-src 'self' 'unsafe-inline'",
                        help="Content-Security-Policy of the page (the ViVeSec's, as far as known)")
    args = parser.parse_args()
    forward_key, context = "", None
    if args.adapter:
        if not args.pki:
            parser.error("--adapter needs --pki")
        import box_pairing
        context = box_pairing.client_context(args.pki)
    else:
        with open(args.forward_key_file, encoding="ascii") as handle:
            forward_key = handle.read().strip()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args, forward_key, context))
    sys.stderr.write("[frame-sim] http://127.0.0.1:%d/ -> %s as %s\n"
                     % (args.port, args.adapter or args.gateway, args.vvs_user))
    server.serve_forever()


if __name__ == "__main__":
    main()
