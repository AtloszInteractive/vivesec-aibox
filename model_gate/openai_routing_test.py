import json
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gate


class Upstream(BaseHTTPRequestHandler):
    seen = []
    def log_message(self, *args):
        pass
    def do_GET(self):
        self.server.calls.append((self.path, self.headers.get('X-Vllm-Priority')))
        self.send_response(200); self.end_headers(); self.wfile.write(b'{}')
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.server.calls.append((self.path, self.headers.get('X-Vllm-Priority')))
        self.send_response(200); self.end_headers(); self.wfile.write(b'{}')


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.gen = ThreadingHTTPServer(('127.0.0.1', 0), Upstream); self.gen.calls = []
        self.emb = ThreadingHTTPServer(('127.0.0.1', 0), Upstream); self.emb.calls = []
        for server in (self.gen, self.emb):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        url = lambda server: 'http://127.0.0.1:%s' % server.server_port
        self.proxy = gate.make_server(gate.ClassGate(grace_seconds=0), url(self.gen), 0,
                                      embed_upstream=url(self.emb))
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.addCleanup(self.proxy.server_close); self.addCleanup(self.proxy.shutdown)
        self.url = url(self.proxy)

    def post(self, path, cls):
        req = urllib.request.Request(self.url + path, data=b'{}', headers={
            'X-GPU-Class': cls, 'X-Vllm-Priority': '-100'})
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()

    def test_routing_and_priority(self):
        for cls in ('chat', 'task', 'background', 'unknown'):
            self.post('/v1/chat/completions', cls)
        self.post('/v1/embeddings', 'task')
        self.post('/api/embed', 'chat')
        with urllib.request.urlopen(self.url + '/v1/models') as r:
            r.read()
        self.assertEqual(self.gen.calls, [('/v1/chat/completions', x) for x in ('0', '1', '2', '2')] +
                         [('/api/embed', None), ('/v1/models', None)])
        self.assertEqual(self.emb.calls, [('/v1/embeddings', '1')])

    def test_without_embedding_upstream_uses_main_server(self):
        upstream = 'http://127.0.0.1:%s' % self.gen.server_port
        proxy = gate.make_server(gate.ClassGate(grace_seconds=0), upstream, 0)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        self.url = 'http://127.0.0.1:%s' % proxy.server_port
        self.post('/v1/embeddings', 'background')
        self.assertEqual(self.gen.calls, [('/v1/embeddings', '2')])
        self.assertEqual(self.emb.calls, [])

    def test_bad_upstream_rejected(self):
        with self.assertRaises(ValueError):
            gate.settings({'MATRIX_GPU_GATE_PORT': '8094',
                           'MATRIX_GPU_GATE_UPSTREAM': 'http://127.0.0.1:42',
                           'MATRIX_GPU_GATE_EMBED_UPSTREAM': 'http://example.com:42'})
