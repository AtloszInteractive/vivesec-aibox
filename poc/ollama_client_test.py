import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import config
import embeddings
import ollama_client


class Server(BaseHTTPRequestHandler):
    seen = []
    data = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        Server.seen.append((self.path, None))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data": [{"id": "model"}]}')

    def do_POST(self):
        Server.seen.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({'data': Server.data}).encode())


class EmbeddingApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Server.seen = []
        Server.data = [{'index': 1, 'embedding': [2]}, {'index': 0, 'embedding': [1]}]
        self.env = mock.patch.dict('os.environ', {'VIVESEC_EMBED_API': 'openai'})
        self.url = mock.patch.object(config, 'OLLAMA_URL', 'http://127.0.0.1:%s' % self.server.server_port)
        self.env.start(); self.url.start()
        self.addCleanup(self.env.stop); self.addCleanup(self.url.stop)

    def test_batch_and_availability(self):
        self.assertTrue(ollama_client.available(force=True))
        self.assertEqual(ollama_client.embed_batch(['one', 'two'], model='model'), [[1], [2]])
        self.assertEqual(Server.seen, [('/v1/models', None), ('/v1/embeddings', {
            'model': 'model', 'input': ['one', 'two'], 'truncate_prompt_tokens': -1})])
        self.assertEqual(embeddings.backend_name(True), 'openai:' + config.EMBED_MODEL)

    def test_backend_identity_distinguishes_servers_and_keeps_ollama_default(self):
        self.assertEqual(embeddings.backend_name(True), 'openai:' + config.EMBED_MODEL)
        with mock.patch.dict('os.environ', {'VIVESEC_EMBED_API': 'ollama'}):
            self.assertEqual(embeddings.backend_name(True), 'ollama:' + config.EMBED_MODEL)
        self.assertEqual(embeddings.backend_name(False), 'fallback:hashing-%dd' % config.FALLBACK_EMBED_DIM)

    def test_wrong_count_and_indices_fail(self):
        for data in ([{'index': 0, 'embedding': [1]}],
                     [{'index': 0, 'embedding': [1]}, {'index': 0, 'embedding': [2]}]):
            Server.data = data
            with self.assertRaisesRegex(ValueError, 'embedding server'):
                ollama_client.embed_batch(['one', 'two'])


if __name__ == '__main__':
    unittest.main()
