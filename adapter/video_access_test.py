"""E71 V2: who may reach a video. Written by the lead chat before the implementation, from
adapter/VIDEO_API.md; the coding chat makes it pass and does not change it.

The video service is a fake that is deliberately untrustworthy: its search returns every
video it holds, whatever it was asked for."""
import json
import os
import threading
import unittest
from unittest.mock import patch

import drivestore
import integration
import store_http_test as base
import video_client
import video_store

ROOM, OTHER = base.ROOM, base.OTHER
BOTH = {"drives": (ROOM + "/", OTHER + "/")}
STRANGER = {"user": "olga", "drives": (OTHER + "/",), "drive": OTHER + "/"}
READER = {"user": "bob", "roles": ("reader",)}
UNKNOWN = "0" * 32
VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 24    # larger than the document limit


class FakeService:
    """The methods of video_client.VideoClient, in memory."""
    enabled = True

    def __init__(self):
        self.held = {}
        self.searches = []
        self.deleted = []
        self.down = False

    def _up(self):
        if self.down:
            raise video_client.VideoUnavailable("down")

    def health(self):
        self._up()
        return {"ok": True, "busy": False, "queued": 0, "index_version": "v"}

    def put(self, video_id, stream, size, transcript=False, language="auto"):
        self._up()
        data = stream.read()
        assert len(data) == size
        self.held[video_id] = {"id": video_id, "state": "ready", "progress": 100, "reason": None,
                               "stale": False, "transcript": "ready" if transcript else "off",
                               "language": "hu", "thumbs": 3, "labels": [],
                               "video": {"seconds": 3.0, "width": 4, "height": 4, "codec": "h264"}}

    def status(self, video_id):
        self._up()
        return self.held.get(video_id)

    def list(self):
        self._up()
        return [{key: v[key] for key in ("id", "state", "progress", "stale")}
                for v in self.held.values()]

    def delete(self, video_id):
        self._up()
        self.deleted.append(video_id)
        return self.held.pop(video_id, None) is not None

    def search(self, video_ids, query, sources, top):
        self._up()
        self.searches.append((sorted(video_ids), query))
        return {"image": [{"video_id": i, "start": 0.0, "end": 1.0, "at": 1.0, "score": 0.2,
                           "thumb": 1} for i in self.held],
                "speech": [{"video_id": i, "start": 0.0, "end": 1.0, "text": "TITKOS MONDAT"}
                           for i in self.held],
                "searched": len(video_ids), "skipped": []}

    def thumb(self, video_id, number):
        self._up()
        return b"\xff\xd8JPEG" if video_id in self.held and number < 3 else None

    def transcript(self, video_id):
        self._up()
        return {"language": "hu", "segments": [{"start": 0.0, "end": 1.0,
                                                "text": "TITKOS MONDAT"}]}


class VideoCase(base.StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.video = FakeService()
        self.library = self.make_library()
        patcher = patch.object(self.service, "VIDEOS", self.library)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_library(self):
        return video_store.VideoLibrary(os.path.join(self.dir.name, "videos"), self.video,
                                        max_bytes=len(VIDEO) + 100, max_seconds=600,
                                        transcript=True)

    def add(self, path, data=VIDEO, **who):
        """Upload, scan and hand over a video; its id."""
        status, body = self.upload(path, data, **(who or BOTH))
        self.assertEqual(202, status, body)
        self.worker.drain()
        self.library.step()
        self.library.step()
        return self.id_of(path)

    def id_of(self, path):
        status, body = self.call("POST", "/api/v1/ui/video/list", {}, **BOTH)
        self.assertEqual(200, status, body)
        found = [v["id"] for v in body["videos"] if v["path"] == path]
        self.assertEqual(1, len(found), body)
        self.assertRegex(found[0], r"\A[0-9a-f]{32}\Z")
        return found[0]

    def listed(self, **who):
        status, body = self.call("POST", "/api/v1/ui/video/list", {}, **who)
        self.assertEqual(200, status, body)
        return sorted(v["path"] for v in body["videos"])

    def get(self, path, extra=None, **who):
        return self.request("GET", path, None, dict(self.headers(**who), **(extra or {})))

    def every_route(self, video_id, **who):
        """{route: (status, raw body)} of every route that names a video."""
        out = {}
        for name, body in (("get", {}), ("meta", {"camera": "x", "recorded_at": None}),
                           ("transcript", {}), ("summary", {}), ("summary", {"start": True}),
                           ("retry", {})):
            status, raw, _ = self.request(
                "POST", "/api/v1/ui/video/" + name,
                json.dumps(dict(body, id=video_id)).encode("utf-8"),
                dict(self.headers(**who), **{"Content-Type": "application/json"}))
            out[name + ("+start" if "start" in body else "")] = (status, raw)
        for name in ("stream", "thumb/1"):
            status, raw, _ = self.get("/api/v1/ui/video/%s/%s" % (video_id, name), **who)
            out[name] = (status, raw)
        return out


class AccessTest(VideoCase):
    def test_another_room_is_the_same_as_unknown_on_every_route(self):
        mine = self.add(ROOM + "/kapu.mp4")
        strangers = self.every_route(mine, **STRANGER)
        unknown = self.every_route(UNKNOWN, **STRANGER)
        self.assertEqual(8, len(strangers))
        for route, answer in strangers.items():
            self.assertEqual(404, answer[0], route)
            self.assertEqual(unknown[route], answer, route)
        self.assertEqual([], self.listed(**STRANGER))
        for route, (status, _raw) in self.every_route(mine, **BOTH).items():
            self.assertNotEqual(404, status, route)

    def test_malformed_ids_do_not_reach_disk_or_service(self):
        self.add(ROOM + "/kapu.mp4")
        for bad in ("A" * 32, "../../secret", "0" * 31, "0" * 33, "", None, 5, ["x"], "0" * 32 + "\n"):
            status, body = self.call("POST", "/api/v1/ui/video/get", {"id": bad}, **BOTH)
            self.assertEqual((404, "not-found"), (status, body.get("error")), repr(bad))
        for bad in ("A" * 32, "..%2f..%2fsecret", "0" * 31):
            self.assertEqual(404, self.get("/api/v1/ui/video/%s/stream" % bad, **BOTH)[0], bad)

    def test_an_acl_rule_applies_at_once_and_everywhere(self):
        video_id = self.add(ROOM + "/titkos/kapu.mp4")
        self.assertEqual(200, self.get("/api/v1/ui/video/%s/stream" % video_id)[0])
        self.write_rules({"paths": {ROOM + "/titkos": {"allow": ["group:investigators"]}}})
        for route, (status, raw) in self.every_route(video_id).items():
            self.assertEqual(404, status, route)
            self.assertNotIn(b"TITKOS", raw)
        self.assertEqual([], self.listed())
        status, body = self.call("POST", "/api/v1/ui/video/search", {"query": "kapu"})
        self.assertEqual((200, [], []), (status, body["image"], body["speech"]))
        self.assertEqual([ROOM + "/titkos/kapu.mp4"], self.listed(groups=("investigators",)))

    def test_a_playback_part_is_checked_again(self):
        video_id = self.add(ROOM + "/kapu.mp4")
        url = "/api/v1/ui/video/%s/stream" % video_id
        self.assertEqual(206, self.get(url, {"Range": "bytes=0-9"})[0])
        self.write_rules({"paths": {ROOM + "/kapu.mp4": {"deny": ["user:anna"]}}})
        self.assertEqual(404, self.get(url, {"Range": "bytes=10-19"})[0])
        self.assertEqual(404, self.get("/api/v1/ui/video/%s/thumb/1" % video_id)[0])

    def test_no_identity_no_answer(self):
        video_id = self.add(ROOM + "/kapu.mp4")
        bare = {k: v for k, v in self.headers().items() if k != "VVS-Identity"}
        for method, path, body in (
                ("POST", "/api/v1/ui/video/list", b"{}"),
                ("POST", "/api/v1/ui/video/search", b'{"query": "x"}'),
                ("POST", "/api/v1/ui/video/get", json.dumps({"id": video_id}).encode()),
                ("GET", "/api/v1/ui/video/%s/stream" % video_id, None),
                ("GET", "/api/v1/ui/video/%s/thumb/1" % video_id, None)):
            status, raw, _ = self.request(method, path, body, bare)
            self.assertIn(status, (401, 403), path)
            self.assertNotIn(b"ftyp", raw)

    def test_a_reader_reads_but_changes_nothing(self):
        video_id = self.add(ROOM + "/kapu.mp4")
        self.assertEqual([ROOM + "/kapu.mp4"], self.listed(**READER))
        self.assertEqual(200, self.get("/api/v1/ui/video/%s/stream" % video_id, **READER)[0])
        for route in ("meta", "retry"):
            status, body = self.call("POST", "/api/v1/ui/video/" + route,
                                     {"id": video_id, "camera": "x", "recorded_at": None}, **READER)
            self.assertEqual((403, "not_allowed"), (status, body["error"]), route)
        self.assertEqual(403, self.upload(ROOM + "/b.mp4", VIDEO, **READER)[0])

    def test_a_vivesecbox_user_sees_no_videos_of_the_local_rooms(self):
        self.add(ROOM + "/kapu.mp4")
        with patch.object(self.service, "INTEGRATION", integration.MODE_VIVESECBOX):
            status, body = self.call("POST", "/api/v1/ui/video/list", {})
            self.assertEqual([], body.get("videos", []), status)
            status, body = self.call("POST", "/api/v1/ui/video/search", {"query": "x"})
            self.assertEqual([], body.get("image", []), status)


class SearchTest(VideoCase):
    def setUp(self):
        super().setUp()
        self.mine = self.add(ROOM + "/kapu.mp4")
        self.theirs = self.add(OTHER + "/raktar.mp4")

    def search(self, body, **who):
        status, out = self.call("POST", "/api/v1/ui/video/search", dict({"query": "furgon"}, **body),
                                **who)
        self.assertEqual(200, status, out)
        return out

    def test_only_visible_ids_are_asked_for_and_foreign_hits_are_dropped(self):
        out = self.search({})
        self.assertEqual([self.mine], self.video.searches[-1][0])
        self.assertEqual([self.mine], [h["id"] for h in out["image"]])
        self.assertEqual([self.mine], [h["id"] for h in out["speech"]])
        self.assertNotIn("raktar", json.dumps(out))
        self.assertNotIn(self.theirs, json.dumps(out))

    def test_ids_and_path_only_narrow(self):
        before = len(self.video.searches)
        for body in ({"ids": []}, {"ids": [self.theirs]}, {"ids": [UNKNOWN]},
                     {"path": ROOM + "/ures"}):
            out = self.search(body)
            self.assertEqual(([], []), (out["image"], out["speech"]), body)
        self.assertEqual(before, len(self.video.searches))
        self.search({"ids": [self.mine, self.theirs]})
        self.assertEqual([self.mine], self.video.searches[-1][0])
        status, _ = self.call("POST", "/api/v1/ui/video/search", {"query": "x", "path": OTHER})
        self.assertIn(status, (403, 404))
        self.search({"ids": [self.theirs]}, **BOTH)
        self.assertEqual([self.theirs], self.video.searches[-1][0])

    def test_malformed_requests(self):
        before = len(self.video.searches)
        for body in ({"query": ""}, {"query": "x" * 301}, {"query": 5}, {"ids": "all"},
                     {"ids": [5]}, {"ids": {"a": 1}}, {"sources": []}, {"sources": ["face"]},
                     {"top": 0}, {"top": 51}, {"top": True}):
            status, out = self.call("POST", "/api/v1/ui/video/search",
                                    dict({"query": "furgon"}, **body))
            self.assertEqual((400, "invalid_request"), (status, out.get("error")), body)
        self.assertEqual(before, len(self.video.searches))

    def test_searches_for_protected_traits_are_refused(self):
        before = len(self.video.searches)
        for query in ("roma férfi", "ROMÁK a kapunál", "cigány", "zsidó ember", "muszlim nő",
                      "beteg ember", "homoszexuális pár", "melegek", "arab férfi",
                      "gypsy man", "jewish person", "muslim woman", "gay couple",
                      "jüdischer Mann", "muslimische Frau", "muslimsk kvinde", "jødisk mand"):
            status, out = self.call("POST", "/api/v1/ui/video/search", {"query": query})
            self.assertEqual((422, "query_not_allowed"), (status, out.get("error")), query)
        self.assertEqual(before, len(self.video.searches))
        for query in ("fekete ruhás nő", "fehér furgon", "piros kabátos ember", "black car",
                      "romantikus étterem", "meleg kabát", "betegszállító autó", "aromás kávé"):
            self.search({"query": query})
        self.assertEqual(before + 8, len(self.video.searches))

    def test_a_service_failure_is_said_not_hidden(self):
        self.video.down = True
        status, out = self.call("POST", "/api/v1/ui/video/search", {"query": "furgon"})
        self.assertEqual((503, "video_unavailable"), (status, out["error"]))


class StoreTest(VideoCase):
    def test_the_content_never_reaches_the_rag(self):
        self.add(ROOM + "/Kapu.MP4")
        self.assertEqual({}, self.rag.contents)
        self.assertEqual([], self.rag.paths("/index/upsert/file/check"))
        record = self.store.records()[0]
        self.assertEqual(("stored", "video"), (record["status"], record["reason"]))
        self.assertEqual("clean", record["scan"])

    def test_the_limits_stay_apart(self):
        self.assertEqual((413, "too_large"), self.err(self.upload(ROOM + "/a.pdf", VIDEO)))
        self.assertEqual((413, "too_large"),
                         self.err(self.upload(ROOM + "/a.mp4", VIDEO + b"x" * 200)))
        self.assertEqual((413, "too_large"),
                         self.err(self.upload(ROOM + "/b.mp4", VIDEO + b"x" * 200, chunked=True)))
        status, body = self.call("GET", "/api/v1/ui/store/info")
        self.assertEqual((4096, len(VIDEO) + 100), (body["max_bytes"], body["video"]["max_bytes"]))
        self.assertEqual([".mov", ".mp4", ".webm"], sorted(body["video"]["extensions"]))

    @staticmethod
    def err(answer):
        return answer[0], answer[1].get("error")

    def test_an_infected_video_is_neither_stored_nor_sent(self):
        self.assertEqual(202, self.upload(ROOM + "/a.mp4", b"EICAR" + VIDEO)[0])
        self.worker.drain()
        self.library.step()
        self.assertEqual({}, self.video.held)
        self.assertEqual([], self.listed())

    def test_the_tile_form_takes_no_video(self):
        status, body = self.call("POST", "/api/v1/ui/store/upload",
                                 {"path": ROOM + "/a.mp4", "content_b64": "AAAA"})
        self.assertEqual((415, "type_not_allowed"), (status, body["error"]))

    def test_switched_off_everything_is_as_before(self):
        off = video_store.VideoLibrary(os.path.join(self.dir.name, "off"), None)
        self.assertFalse(off.enabled)
        with patch.object(self.service, "VIDEOS", off):
            self.assertEqual((415, "type_not_allowed"), self.err(self.upload(ROOM + "/a.mp4", b"x")))
            self.assertIsNone(self.call("GET", "/api/v1/ui/store/info")[1]["video"])
            self.assertEqual(404, self.call("POST", "/api/v1/ui/video/list", {})[0])
            self.assertEqual(404, self.get("/api/v1/ui/video/%s/stream" % UNKNOWN)[0])

    def test_indexing_again_keeps_the_id(self):
        video_id = self.add(ROOM + "/kapu.mp4")
        self.service._store_index(ROOM + "/kapu.mp4")
        self.library.step()
        self.assertEqual(video_id, self.id_of(ROOM + "/kapu.mp4"))
        self.assertEqual([], self.video.deleted)

    def test_delete_hides_at_once_and_cleans_up_when_the_service_is_back(self):
        for path in ("/a/kapu.mp4", "/a/b/raktar.mp4", "/marad.mp4"):
            self.add(ROOM + path)
        gone = [self.id_of(ROOM + "/a/kapu.mp4"), self.id_of(ROOM + "/a/b/raktar.mp4")]
        self.video.down = True
        status, body = self.call("POST", "/api/v1/ui/store/delete", {"path": ROOM + "/a"})
        self.assertEqual(200, status, body)
        self.library.step()
        self.assertEqual([ROOM + "/marad.mp4"], self.listed())
        for video_id in gone:
            for route, (status, _raw) in self.every_route(video_id).items():
                self.assertEqual(404, status, route)
        # The deletion is still owed after a restart of the adapter.
        self.video.down = False
        again = self.make_library()
        again.step()
        self.assertEqual(sorted(gone), sorted(self.video.deleted))
        self.assertEqual(1, len(self.video.held))

    def test_an_overwritten_video_gets_a_new_id(self):
        old = self.add(ROOM + "/kapu.mp4")
        status, _ = self.upload(ROOM + "/kapu.mp4", VIDEO + b"new", overwrite=True)
        self.assertEqual(202, status)
        self.worker.drain()
        self.library.step()
        self.library.step()
        new = self.id_of(ROOM + "/kapu.mp4")
        self.assertNotEqual(old, new)
        self.assertEqual([old], self.video.deleted)
        self.assertEqual(404, self.get("/api/v1/ui/video/%s/stream" % old)[0])

    def test_orphans_go_but_an_unreadable_register_deletes_nothing(self):
        mine = self.add(ROOM + "/kapu.mp4")
        self.video.held[UNKNOWN] = dict(self.video.held[mine], id=UNKNOWN)
        self.make_library().step()
        self.assertEqual([UNKNOWN], self.video.deleted)
        folder = os.path.join(self.dir.name, "videos")
        for name in os.listdir(folder):
            if os.path.isfile(os.path.join(folder, name)):
                with open(os.path.join(folder, name), "wb") as handle:
                    handle.write(b"{ not json")
        broken = self.make_library()
        broken.step()
        self.assertEqual([UNKNOWN], self.video.deleted)
        self.assertIn(mine, self.video.held)

    def test_a_file_that_vanished_from_the_disk_is_not_served(self):
        video_id = self.add(ROOM + "/kapu.mp4")
        self.store.remove(ROOM + "/kapu.mp4")
        self.assertEqual(404, self.get("/api/v1/ui/video/%s/stream" % video_id)[0])

    def test_events_name_who_did_what(self):
        self.add(ROOM + "/kapu.mp4")
        self.call("POST", "/api/v1/ui/store/delete", {"path": ROOM + "/kapu.mp4"})
        with open(os.path.join(self.dir.name, "store", "events.jsonl"), encoding="utf-8") as log:
            text = log.read()
        self.assertIn("anna", text)
        self.assertNotIn("TITKOS", text)


class StreamTest(VideoCase):
    def setUp(self):
        super().setUp()
        self.url = "/api/v1/ui/video/%s/stream" % self.add(ROOM + "/kapu.mp4")
        self.size = len(VIDEO)

    def test_ranges(self):
        for value, first, last in (("bytes=0-3", 0, 3), ("bytes=10-", 10, self.size - 1),
                                   ("bytes=-5", self.size - 5, self.size - 1),
                                   ("bytes=5-99999999", 5, self.size - 1)):
            status, raw, response = self.get(self.url, {"Range": value})
            self.assertEqual(206, status, value)
            self.assertEqual(VIDEO[first:last + 1], raw, value)
            self.assertEqual("bytes %d-%d/%d" % (first, last, self.size),
                             response.getheader("Content-Range"))
            self.assertEqual(str(len(raw)), response.getheader("Content-Length"))

    def test_unsatisfiable(self):
        for value in ("bytes=%d-" % self.size, "bytes=-0"):
            status, raw, response = self.get(self.url, {"Range": value})
            self.assertEqual(416, status, value)
            self.assertEqual("bytes */%d" % self.size, response.getheader("Content-Range"))
            self.assertNotIn(b"ftyp", raw)

    def test_whole_file_and_headers(self):
        for value in (None, "bytes=0-1,5-6", "bytes=9-3", "bytes=a-b", "items=0-3", "bytes=--5"):
            status, raw, response = self.get(self.url, {"Range": value} if value else None)
            self.assertEqual((200, VIDEO), (status, raw), value)
            for name, wanted in (("Accept-Ranges", "bytes"), ("Content-Type", "video/mp4"),
                                 ("X-Content-Type-Options", "nosniff"),
                                 ("Cache-Control", "private, no-store")):
                self.assertEqual(wanted, response.getheader(name), name)

    def test_the_file_is_not_read_into_memory(self):
        with patch.object(drivestore.DriveStore, "read_bytes",
                          side_effect=AssertionError("read_bytes")):
            self.assertEqual(206, self.get(self.url, {"Range": "bytes=0-3"})[0])

    def test_parallel_parts(self):
        got = {}

        def part(n):
            got[n] = self.get(self.url, {"Range": "bytes=%d-%d" % (n * 100, n * 100 + 99)})[1]

        threads = [threading.Thread(target=part, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual({n: VIDEO[n * 100:n * 100 + 100] for n in range(8)}, got)


if __name__ == "__main__":
    unittest.main()
