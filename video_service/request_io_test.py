import io
import unittest
from email.message import Message
from unittest.mock import patch

import request_io


def headers(*items):
    result = Message()
    for key, value in items:
        result.add_header(key, value)
    return result


class Connection:
    def __init__(self):
        self.timeout = 9

    def gettimeout(self):
        return self.timeout

    def settimeout(self, timeout):
        self.timeout = timeout


class RequestIOTest(unittest.TestCase):
    def test_unicode_key_compared_as_wire_bytes(self):
        key = "ő" * 32
        self.assertTrue(request_io.key_matches(key, key.encode("utf-8")))
        self.assertFalse(request_io.key_matches(key, ("ö" * 32).encode("utf-8")))
        self.assertFalse(request_io.key_matches(key, None))

    def test_length_and_framing(self):
        cases = [
            (headers(), 411),
            (headers(("Content-Length", "4"), ("Content-Length", "4")), 400),
            (headers(("Content-Length", "4"), ("Transfer-Encoding", "chunked")), 400),
            (headers(("Content-Length", "-1")), 400),
            (headers(("Content-Length", "9" * 100)), 400),
            (headers(("Content-Length", "11")), 413),
        ]
        for value, status in cases:
            with self.subTest(status=status), self.assertRaises(request_io.RequestError) as error:
                request_io.content_length(value, 10)
            self.assertEqual(error.exception.status, status)
        self.assertEqual(request_io.content_length(headers(("Content-Length", "10")), 10), 10)

    def test_copy_incomplete_and_timeout_restore(self):
        connection = Connection()
        with self.assertRaises(request_io.RequestError) as error:
            request_io.copy_body(io.BytesIO(b"abc"), connection, 4, io.BytesIO(), 10)
        self.assertEqual(error.exception.code, "incomplete")
        self.assertEqual(connection.timeout, 9)
        with patch.object(request_io.time, "monotonic", side_effect=[0, 11]):
            with self.assertRaises(request_io.RequestError):
                request_io.copy_body(io.BytesIO(b"a"), connection, 1, io.BytesIO(), 10)
        self.assertEqual(connection.timeout, 9)

    def test_json_size_invalid_json_and_success(self):
        connection = Connection()
        for content in (b"{", b'{"value":NaN}', b'{"x":1,"x":2}', b"\xff"):
            with self.subTest(content=content), self.assertRaises(request_io.RequestError):
                request_io.read_search_json(io.BytesIO(content), connection,
                                            headers(("Content-Length", str(len(content)))), 1)
        data = b'{"video_ids":[],"query":"hi"}'
        self.assertEqual(request_io.read_search_json(io.BytesIO(data), connection,
                         headers(("Content-Length", str(len(data)))), 1)["video_ids"], [])
        with self.assertRaises(request_io.RequestError) as error:
            request_io.read_search_json(io.BytesIO(), connection,
                                       headers(("Content-Length", "262145")), 1)
        self.assertEqual(error.exception.status, 413)


if __name__ == "__main__":
    unittest.main()
