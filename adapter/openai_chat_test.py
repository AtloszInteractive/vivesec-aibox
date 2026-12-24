"""OpenAI-compatible chat over a real local HTTP connection."""
import base64
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import gpu_gate
import llm
import model_warmup
import office_agent
import openai_chat
import video_summary


class Server(BaseHTTPRequestHandler):
    calls = []
    reply = {}
    status = 200
    events = None
    hold = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        Server.calls.append((self.path, None, dict(self.headers)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data": []}')

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        Server.calls.append((self.path, body, dict(self.headers)))
        self.send_response(Server.status)
        self.send_header('Content-Type', 'text/event-stream' if Server.events is not None else 'application/json')
        self.end_headers()
        data = (b''.join(b'data: ' + json.dumps(event).encode() + b'\n\n' if not isinstance(event, bytes)
                         else b'data: ' + event + b'\n\n' for event in Server.events)
                if Server.events is not None else json.dumps(Server.reply).encode())
        self.wfile.write(data)
        self.wfile.flush()
        if Server.hold is not None:
            Server.hold.wait(4)


def completion(content='answer', reason='stop'):
    return {'choices': [{'message': {'content': content, 'reasoning_content': 'thought'},
                         'finish_reason': reason}],
            'usage': {'completion_tokens': 9, 'prompt_tokens': 12}}


class ChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Server.calls, Server.reply, Server.status, Server.events, Server.hold = [], completion(), 200, None, None
        self.url = mock.patch.object(llm, 'OLLAMA_URL', 'http://127.0.0.1:%d' % self.server.server_port)
        self.api = mock.patch.object(llm, 'LLM_API', 'openai')
        self.url.start(); self.api.start()
        self.addCleanup(self.url.stop); self.addCleanup(self.api.stop)

    def test_request_mapping_and_images(self):
        schema = {'type': 'object', 'properties': {'x': {'type': 'string'}}}
        png, jpeg = b'\x89PNG\r\n\x1a\n123', b'\xff\xd8\xffx'
        sampling = {'repeat_penalty': 1.1, 'top_p': .8, 'top_k': 30, 'min_p': .1,
                    'presence_penalty': .2, 'frequency_penalty': .3, 'repeat_last_n': 5,
                    'draft_num_predict': 4}
        with gpu_gate.work_class('task'):
            text, tokens, ns = llm._chat_call('s', 'u', stream=False, num_predict=44, num_ctx=999,
                                               think='low', response_format=schema,
                                               sampling=sampling, images=[png, jpeg])
        self.assertEqual((text, tokens), ('answer', 9))
        self.assertGreater(ns, 0)
        path, raw, headers = Server.calls[-1]
        body = json.loads(raw)
        self.assertEqual(path, '/v1/chat/completions')
        self.assertEqual(headers['X-Vllm-Priority'], '1')
        self.assertEqual(body['max_tokens'], 44)
        self.assertEqual(body['repetition_penalty'], 1.1)
        for k in ('temperature', 'seed', 'top_p', 'top_k', 'min_p', 'presence_penalty', 'frequency_penalty'):
            self.assertIn(k, body)
        for k in ('options', 'num_ctx', 'repeat_last_n', 'draft_num_predict'):
            self.assertNotIn(k, body)
        self.assertEqual(body['chat_template_kwargs'], {'enable_thinking': True})
        self.assertEqual(body['reasoning_effort'], 'low')
        self.assertEqual(body['response_format'], {'type': 'json_schema', 'json_schema': {'name': 'response', 'schema': schema}})
        parts = body['messages'][-1]['content']
        self.assertEqual(parts[0], {'type': 'text', 'text': 'u'})
        self.assertEqual(parts[1]['image_url']['url'], 'data:image/png;base64,' + base64.b64encode(png).decode())
        self.assertEqual(parts[2]['image_url']['url'], 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode())
        for value in (True, False):
            llm._chat_call('s', 'u', stream=False, think=value, response_format='json')
            body = json.loads(Server.calls[-1][1])
            self.assertEqual(body['chat_template_kwargs'], {'enable_thinking': value})
            self.assertEqual(body['response_format'], {'type': 'json_object'})

    def test_empty_schema_and_unknown_image(self):
        llm._chat_call('s', 'u', stream=False, response_format={})
        self.assertEqual(json.loads(Server.calls[-1][1])['response_format']['json_schema']['schema'], {})
        with self.assertRaisesRegex(ValueError, 'image format'):
            llm._chat_call('s', 'u', stream=False, images=[b'not an image'])

    def test_stream_reasoning_usage_finish_and_progress(self):
        Server.events = [{'choices': [{'delta': {'reasoning': 'why'}}]},
                         {'choices': [{'delta': {'content': 'answer'}}]},
                         {'choices': [{'delta': {}, 'finish_reason': 'length'}]},
                         {'choices': [], 'usage': {'completion_tokens': 8, 'prompt_tokens': 10}}, b'[DONE]']
        progress = []
        text, tokens, ns = llm._chat_call('s', 'u', stream=True, progress_callback=lambda c, t: progress.append((c, t)))
        self.assertEqual((text, tokens, llm.last_done_reason()), ('answer', 8, 'length'))
        self.assertGreaterEqual(ns, 0)
        self.assertIn((9, 8), progress)
        self.assertTrue(json.loads(Server.calls[-1][1])['stream_options']['include_usage'])

    def test_truncated_and_error_streams_fail(self):
        for events in ([{'choices': [{'delta': {'content': 'incomplete'}}]}],
                       [{'error': {'message': 'failed'}}], [{'error': {}}]):
            Server.events = events
            with self.assertRaises(RuntimeError):
                llm._chat_call('s', 'u', stream=True)
        Server.events = [{'choices': [{'delta': {'content': 'ok'}, 'finish_reason': 'stop'}]}]
        self.assertEqual(llm._chat_call('s', 'u', stream=True)[0], 'ok')

    def test_cancel_stream(self):
        event = threading.Event()
        event.set()
        Server.events = [{'choices': [{'delta': {'content': 'x'}}]}, b'[DONE]']
        with self.assertRaises(llm.GenerationCancelled):
            llm._chat_call('s', 'u', stream=True, cancel_event=event)

    def test_cancel_during_stalled_stream(self):
        cancel, release, progress = threading.Event(), threading.Event(), threading.Event()
        Server.hold = release
        Server.events = [{'choices': [{'delta': {'content': 'partial'}}]}]
        results = []
        def run():
            try:
                llm._chat_call('s', 'u', stream=True, cancel_event=cancel,
                               progress_callback=lambda *_: progress.set(), timeout=10)
            except Exception as exc:
                results.append(exc)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.assertTrue(progress.wait(2))
        cancel.set()
        worker.join(2)
        release.set()
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(results[0], llm.GenerationCancelled)

    def test_deadline_during_stalled_stream(self):
        release = threading.Event()
        Server.hold = release
        Server.events = [{'choices': [{'delta': {'content': 'partial'}}]}]
        try:
            with self.assertRaises(TimeoutError):
                llm._chat_call('s', 'u', stream=True, timeout=0.3)
        finally:
            release.set()

    def test_usage_and_thinking_conversion(self):
        result = openai_chat.response(completion(), 123)
        self.assertEqual(result['message'], {'content': 'answer', 'thinking': 'thought'})
        self.assertEqual((result['eval_count'], result['prompt_eval_count'], result['eval_duration']),
                         (9, 12, 123))

    def test_broker_forces_background_and_priority(self):
        broker = gpu_gate.start_broker(gpu_gate.GpuGate(grace_seconds=0), llm.OLLAMA_URL, 0)
        self.addCleanup(broker.server_close)
        self.addCleanup(broker.shutdown)
        Server.reply = completion()
        import urllib.request
        req = urllib.request.Request('http://127.0.0.1:%s/v1/chat/completions' % broker.server_port,
                                     data=b'{"stream":false}',
                                     headers={'X-GPU-Class': 'chat', 'X-Vllm-Priority': '-9'})
        with urllib.request.urlopen(req, timeout=5) as reply:
            reply.read()
        self.assertEqual(Server.calls[-1][2]['X-Gpu-Class'], 'background')
        self.assertEqual(Server.calls[-1][2]['X-Vllm-Priority'], '2')

    def test_http_context_error_body_survives(self):
        Server.status = 400
        Server.reply = {'error': {'message': "This model's maximum context length is 4096 tokens."}}
        for stream in (True, False):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                llm._chat_call('s', 'u', stream=stream, cancel_event=threading.Event())
            body = office_agent._error_body(caught.exception)
            self.assertTrue(office_agent._too_long(caught.exception, body))

    def test_video_summary_json(self):
        Server.reply = completion(json.dumps({'text': 'summary', 'points': []}))
        result = video_summary._call('Summarize', ['evidence'], threading.Event())
        self.assertEqual(result['text'], 'summary')
        self.assertEqual(json.loads(Server.calls[-1][1])['response_format'], {'type': 'json_object'})

    def test_default_ollama_payload_unchanged(self):
        Server.reply = {'message': {'content': 'ok'}, 'eval_count': 2}
        with mock.patch.object(llm, 'LLM_API', 'ollama'), mock.patch.object(llm, 'SAMPLING', {}), \
             mock.patch.object(llm, 'NUM_CTX', 0), mock.patch.object(llm, 'NUM_PREDICT', 0), \
             mock.patch.object(llm, 'SEED', None), mock.patch.object(llm, 'THINK', 'auto'), \
             mock.patch.object(llm, 'THINK_LEVEL', ''):
            llm._chat_call('s', 'u', stream=False)
        path, raw, headers = Server.calls[-1]
        self.assertEqual(path, '/api/chat')
        expected = {'model': llm.GEN_MODEL, 'messages': [{'role': 'system', 'content': 's'},
                    {'role': 'user', 'content': 'u'}], 'stream': False,
                    'options': {'temperature': llm.TEMPERATURE}}
        self.assertEqual(raw, json.dumps(expected).encode())
        self.assertNotIn('X-Vllm-Priority', headers)

    def test_unset_api_matches_base_request_bytes_and_headers(self):
        # Captured from HEAD:adapter/llm.py with the same arguments and settings.
        expected = (b'{"model": "fixture-model", "messages": [{"role": "system", "content": "s"}, '
                    b'{"role": "assistant", "content": "earlier"}, {"role": "user", "content": "u", '
                    b'"images": ["iVBORw0KGgpoZWxsbw=="]}], "stream": false, "options": '
                    b'{"temperature": 0.25, "seed": 17, "top_p": 0.8, "num_predict": 44, '
                    b'"num_ctx": 4096}, "format": "json", "think": false}')
        script = """
import os
import llm
assert 'ADAPTER_LLM_API' not in os.environ and llm.LLM_API == 'ollama'
llm.GEN_MODEL = 'fixture-model'
llm.TEMPERATURE = 0.25
llm.SEED = 17
llm.SAMPLING = {'top_p': 0.8}
llm.NUM_PREDICT = 0
llm.NUM_CTX = 0
llm.THINK = 'auto'
llm.THINK_LEVEL = ''
llm._chat_call('s', 'u', history=[{'role': 'assistant', 'content': 'earlier'}],
               num_predict=44, num_ctx=4096, think=False, response_format='json',
               images=[bytes.fromhex('89504e470d0a1a0a68656c6c6f')], stream=False)
"""
        Server.reply = {'message': {'content': 'ok'}}
        env = os.environ.copy()
        env.pop('ADAPTER_LLM_API', None)
        env['OLLAMA_URL'] = 'http://127.0.0.1:%s' % self.server.server_port
        subprocess.run([sys.executable, '-c', script], cwd=os.path.dirname(__file__),
                       env=env, check=True, capture_output=True, timeout=10)
        path, raw, headers = Server.calls[-1]
        self.assertEqual(path, '/api/chat')
        self.assertEqual(raw, expected)
        self.assertEqual(headers, {
            'Accept-Encoding': 'identity', 'Content-Length': str(len(expected)),
            'Host': '127.0.0.1:%s' % self.server.server_port,
            'User-Agent': 'Python-urllib/%s.%s' % sys.version_info[:2],
            'X-Gpu-Class': 'chat', 'Content-Type': 'application/json', 'Connection': 'close'})
        self.assertNotIn('X-Vllm-Priority', headers)

    def test_health_and_warmup(self):
        self.assertTrue(llm._ollama_up())
        warm = model_warmup.Warmup(llm.OLLAMA_URL, 'm',
                                   api='openai', start=lambda target: target())
        self.assertTrue(warm.loading())
        warm.nudge()
        self.assertFalse(warm.loading())
        self.assertEqual([x[0] for x in Server.calls], ['/v1/models', '/v1/models'])
        warm.get_json = mock.Mock(side_effect=ConnectionRefusedError('unavailable'))
        warm._last_check = None
        warm.nudge()
        self.assertTrue(warm.loading())
        self.assertEqual(len(Server.calls), 2)
        warm.get_json = lambda *_: {"data": []}
        warm._last_check = None
        warm.nudge()
        self.assertFalse(warm.loading())


if __name__ == '__main__':
    unittest.main()
