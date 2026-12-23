import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import video_client
import video_store
import video_summary
from drivestore import DriveStore


class Store:
    def __init__(self, filename):
        self.filename = filename

    def canonical(self, path):
        return path

    def file_version(self, path):
        try:
            s = os.stat(self.filename)
            return s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino
        except FileNotFoundError:
            return None

    def open_file(self, path):
        f = open(self.filename, "rb")
        return f, os.fstat(f.fileno()).st_size

    def check_available(self):
        pass

    reconcile_file_version = file_version


class Client:
    enabled = True

    def __init__(self):
        self.held = {}
        self.deleted = []
        self.puts = []
        self.down = False

    def list(self):
        if self.down:
            raise video_client.VideoUnavailable("down")
        return [{"id": key} for key in self.held]

    def status(self, video_id):
        return self.held.get(video_id)

    def put(self, video_id, stream, size, transcript=False, language="auto"):
        self.puts.append((video_id, stream.read(), transcript, language))
        self.held[video_id] = {"id": video_id, "state": "ready", "progress": 100,
                               "video": {"seconds": 2}}

    def delete(self, video_id):
        self.deleted.append(video_id)
        self.held.pop(video_id, None)


class VideoStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "registry")
        self.file = os.path.join(self.tmp.name, "file")
        with open(self.file, "wb") as f:
            f.write(b"video")
        self.store = Store(self.file)
        self.client = Client()
        self.lib = video_store.VideoLibrary(self.root, self.client, transcript=True)
        self.path = "/storage/local/room/video.mp4"

    def test_register_poll_snapshot_restart_and_lost_video(self):
        record = self.lib.register(self.path, self.store)
        self.assertEqual(record["id"], self.lib.register(self.path, self.store)["id"])
        self.lib.step()
        self.lib.step()
        self.assertEqual("ready", self.lib.records()[0]["status"]["state"])
        self.assertEqual(b"video", self.client.puts[0][1])
        self.assertTrue(self.client.puts[0][2])
        snapshot = self.lib.records()
        snapshot[0]["status"]["state"] = "changed"
        self.assertEqual("ready", self.lib.records()[0]["status"]["state"])
        self.client.held.clear()
        restarted = video_store.VideoLibrary(self.root, self.client)
        restarted.step()  # no store: do not infer identity or hand over
        self.assertEqual(1, len(self.client.puts))
        restarted.bind(lambda: self.store, lambda: False)
        restarted.step()
        self.assertEqual(2, len(self.client.puts))

    def test_reconcile_after_remove_and_restart(self):
        record = self.lib.register(self.path, self.store)
        self.lib.step()
        self.client.down = True
        self.lib.remove("/storage/local/room")
        self.lib.step()
        self.assertEqual([], self.lib.records())
        self.client.down = False
        video_store.VideoLibrary(self.root, self.client).step()
        self.assertEqual([record["id"]], self.client.deleted)

    def test_corruption_and_durability_failure_fail_closed(self):
        record = self.lib.register(self.path, self.store)
        self.lib.step()
        with open(os.path.join(self.root, "register.json"), "w", encoding="utf-8") as f:
            f.write("{bad")
        self.lib.step()
        self.assertEqual([], self.client.deleted)
        self.assertIn(record["id"], self.client.held)
        with self.assertRaises(ValueError):
            self.lib.register(self.path, self.store)
        self.assertEqual([], self.lib.records())

    def test_write_failure_does_not_replace_record(self):
        before = self.lib.register(self.path, self.store)
        with patch.object(self.lib, "_write", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.lib.update_meta(before["id"], "camera", None)
        self.assertEqual("", self.lib.records()[0]["camera"])

    def test_too_long_is_terminal_and_service_copy_deleted(self):
        record = self.lib.register(self.path, self.store)
        self.lib.max_seconds = 1
        self.lib.step()
        self.lib.step()
        self.assertEqual("too_long", self.lib.records()[0]["status"]["reason"])
        self.assertNotIn(record["id"], self.client.held)
        self.lib.step()
        self.assertEqual(1, len(self.client.puts))
        self.assertIsNotNone(self.lib.retry(record["id"]))
        self.assertIsNone(self.lib.retry(record["id"]))

    def test_replacement_during_put_does_not_resurrect(self):
        record = self.lib.register(self.path, self.store)
        original_put = self.client.put

        def remove_during_put(*args, **kwargs):
            self.lib.remove(self.path)
            return original_put(*args, **kwargs)

        self.client.put = remove_during_put
        self.lib.step()
        self.assertEqual([], self.lib.records())
        self.lib.step()
        self.assertNotIn(record["id"], self.client.held)

    def test_locked_and_disabled_do_not_create(self):
        self.lib.bind(lambda: self.store, lambda: True)
        self.lib.step()
        self.assertFalse(os.path.exists(self.root))
        off = video_store.VideoLibrary.from_env({"ADAPTER_VIDEO_DIR": self.root})
        off.start()
        off.step()
        self.assertEqual([], off.records())
        self.assertEqual(0, off.remove(self.path))
        self.assertFalse(off.enabled)
        self.assertFalse(os.path.exists(self.root))

    def test_service_io_does_not_hold_registry_lock(self):
        record = self.lib.register(self.path, self.store)
        entered = threading.Event()
        release = threading.Event()
        original_put = self.client.put

        def delayed(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test timed out")
            return original_put(*args, **kwargs)

        self.client.put = delayed
        worker = threading.Thread(target=self.lib.step)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertIsNotNone(self.lib.update_meta(record["id"], "new camera", None))
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual("new camera", self.lib.records()[0]["camera"])

    @unittest.skipIf(os.name == "nt", "POSIX mode bits")
    def test_register_is_owner_only(self):
        self.lib.register(self.path, self.store)
        self.assertEqual(0o700, os.stat(self.root).st_mode & 0o777)
        self.assertEqual(0o600, os.stat(os.path.join(self.root, "register.json")).st_mode & 0o777)

    def test_from_env(self):
        keyfile = os.path.join(self.tmp.name, "key")
        with open(keyfile, "w", encoding="utf-8") as f:
            f.write("x" * 32)
        lib = video_store.VideoLibrary.from_env({
            "ADAPTER_VIDEO": "on", "ADAPTER_VIDEO_URL": "http://127.0.0.1:8087",
            "ADAPTER_VIDEO_KEY_FILE": keyfile, "ADAPTER_VIDEO_DIR": self.root,
            "ADAPTER_VIDEO_TRANSCRIPT": "on", "ADAPTER_VIDEO_LANGUAGE": "hu",
            "ADAPTER_VIDEO_MAX_BYTES": "123", "ADAPTER_VIDEO_MAX_SECONDS": "9"})
        self.assertTrue(lib.enabled)
        self.assertEqual((123, 9, True, "hu"),
                         (lib.max_bytes, lib.max_seconds, lib.transcript, lib.language))
        self.assertFalse(os.path.exists(self.root))

    def test_restore_keeps_ids_and_reads_legacy_inode_data(self):
        original = self.lib.register(self.path, self.store)
        self.lib.step()
        self.lib.step()
        registry = Path(self.root, "register.json")
        payload = json.loads(registry.read_text(encoding="utf-8"))
        payload["records"][0]["identity"] = [999, 999]
        registry.write_text(json.dumps(payload), encoding="utf-8")
        restored = self.file + ".copy"
        shutil.copy2(self.file, restored)
        self.assertNotEqual(os.stat(self.file).st_ino, os.stat(restored).st_ino)
        store = Store(restored)
        restarted = video_store.VideoLibrary(self.root, self.client)
        restarted.bind(lambda: store, lambda: False)
        self.assertTrue(restarted.step())
        self.assertEqual(original["id"], restarted.register(self.path, store)["id"])
        self.assertNotIn("identity", restarted.records()[0])
        self.assertEqual([], self.client.deleted)
        self.assertEqual(1, len(self.client.puts))

    def test_external_change_replaces_id_but_missing_file_is_removed(self):
        old = self.lib.register(self.path, self.store)["id"]
        self.lib.step()
        Path(self.file).write_bytes(b"replacement")
        self.assertTrue(self.lib.step())
        new = self.lib.records()[0]["id"]
        self.assertNotEqual(old, new)
        self.assertEqual([old], self.client.deleted)
        self.assertIn(new, self.client.held)
        os.unlink(self.file)
        self.assertTrue(self.lib.step())
        self.assertEqual([], self.lib.records())
        self.assertEqual([old, new], self.client.deleted)

    def test_missing_store_defers_all_deletion(self):
        root = Path(self.tmp.name, "store")
        store = DriveStore(str(root))
        room = store.create_room("videos")
        video = root / "rooms" / "videos" / "sample.mp4"
        video.write_bytes(b"video")
        record = self.lib.register(room + "/sample.mp4", store)
        self.assertTrue(self.lib.step())
        orphan = "f" * 32
        self.client.held[orphan] = dict(self.client.held[record["id"]], id=orphan)
        moved = root.with_name("store-away")
        root.rename(moved)
        try:
            self.assertFalse(self.lib.step())
            self.assertEqual([], self.client.deleted)
            self.assertEqual([record["id"]], [r["id"] for r in self.lib.records()])
        finally:
            moved.rename(root)
        with patch("drivestore.os.scandir", side_effect=PermissionError):
            self.assertFalse(self.lib.step())
            self.assertEqual([], self.client.deleted)
        self.assertTrue(self.lib.step())
        self.assertEqual([orphan], self.client.deleted)

    def test_missing_room_keeps_its_videos_and_does_not_stop_the_others(self):
        root = Path(self.tmp.name, "store")
        store = DriveStore(str(root))
        rooms = {name: store.create_room(name) for name in ("away", "here")}
        for name in rooms:
            (root / "rooms" / name / "sample.mp4").write_bytes(b"video")
        self.lib.bind(lambda: store, lambda: False)
        kept = self.lib.register(rooms["away"] + "/sample.mp4", store)["id"]
        self.assertTrue(self.lib.step())
        folder = root / "rooms" / "away"
        folder.rename(root / "away")
        added = self.lib.register(rooms["here"] + "/sample.mp4", store)["id"]
        self.assertTrue(self.lib.step())
        self.assertEqual({kept, added}, set(self.client.held))
        self.assertEqual({kept, added}, {r["id"] for r in self.lib.records()})
        self.assertEqual([], self.client.deleted)
        (root / "away").rename(folder)
        self.assertTrue(self.lib.step())
        self.assertEqual({kept, added}, {r["id"] for r in self.lib.records()})

    def test_capacity_refusals_do_not_delay_polling(self):
        for code in ("queue_full", "no_space"):
            with self.subTest(code=code):
                client = Client()
                lib = video_store.VideoLibrary(self.root + code, client)
                waiting = lib.register(self.path, self.store)["id"]
                running = lib.register(self.path + ".mp4", self.store)["id"]
                client.held[running] = {"id": running, "state": "analyzing", "progress": 64}
                refusal = video_client.VideoUnavailable(
                    "capacity", code=code, status=503 if code == "queue_full" else 507)
                with patch.object(client, "put", side_effect=refusal), patch.object(
                        video_store.LOG, "warning") as warn:
                    self.assertTrue(lib.step())
                    self.assertEqual(code == "no_space", warn.called)
                states = {r["id"]: r["status"] for r in lib.records()}
                self.assertEqual("waiting", states[waiting]["state"])
                self.assertEqual(64, states[running]["progress"])

    def test_delete_overwrite_and_retry_release_cached_text(self):
        for operation in ("delete", "overwrite", "retry"):
            with self.subTest(operation=operation):
                record = self.lib.register(self.path, self.store)
                self.lib._change(self.lib._current(record["id"]), status={"state": "failed"})
                queue = []
                with patch.object(video_summary, "_summarize", return_value={"text": "old text"}):
                    class Scheduler:
                        def submit(self, *args, worker):
                            queue.append(worker)

                    video_summary.start(self.lib, record, {"segments": [
                        {"start": 0, "end": 1, "text": "old text"}]}, Scheduler(), "user", "room")
                    queue[0](threading.Event())
                    self.assertEqual("old text", video_summary.read(self.lib, record)["text"])
                    if operation == "delete":
                        self.lib.remove(self.path)
                    elif operation == "overwrite":
                        with open(self.file, "ab") as file:
                            file.write(b"+")
                        self.lib.register(self.path, self.store)
                    else:
                        self.assertIsNotNone(self.lib.retry(record["id"]))
                    self.assertNotIn(record["id"], video_summary._states(self.lib))
                    queue[0](threading.Event())
                    self.assertEqual("none", video_summary.read(self.lib, record)["state"])


if __name__ == "__main__":
    unittest.main()
