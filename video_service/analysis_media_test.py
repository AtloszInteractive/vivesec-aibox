import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

import analysis

try:
    import av
    import numpy
except ImportError:
    av = None


@unittest.skipUnless(av and shutil.which("ffmpeg"), "PyAV, numpy and ffmpeg are required")
class MediaTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.config = {"timeout": 30, "max_pixels": 1000000, "max_seconds": 4,
                       "fps": 1, "threads": 2}

    def path(self, name):
        return os.path.join(self.temporary.name, name)

    def ffmpeg(self, *args):
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def damage_packet(self, source, kind, offset):
        with av.open(source) as container:
            packets = [(packet.pos, packet.size) for packet in container.demux(**{kind: 0})
                       if packet.pos is not None and packet.size > 40]
        position, _ = packets[2]
        with open(source, "rb") as handle:
            data = bytearray(handle.read())
        data[position + offset:position + offset + 24] = bytes([255]) * 24
        damaged = self.path("damaged.mp4")
        with open(damaged, "wb") as handle:
            handle.write(data)
        errors, decoded = 0, 0
        with av.open(damaged) as container:
            for packet in container.demux(**{kind: 0}):
                try:
                    decoded += len(packet.decode())
                except av.error.InvalidDataError:
                    errors += 1
        self.assertGreater(errors, 0)
        self.assertGreater(decoded, 0)
        return damaged

    def extract(self, path):
        seconds = analysis._duration(path, self.config, mock.Mock())
        frames = self.path("frames")
        os.mkdir(frames)
        analysis._extract(path, frames, self.config, seconds, mock.Mock())
        return sorted(os.listdir(frames))

    def test_damaged_video_is_analysed(self):
        source = self.path("original.mp4")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=15:d=4",
                    "-c:v", "libx264", "-g", "15", source)
        damaged = self.damage_packet(source, "video", 0)
        self.assertEqual(len(self.extract(damaged)), 4)

    def test_browser_vfr_webm_without_default_duration_is_analysed(self):
        source = self.path("original.webm")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=15:d=4",
                    "-vf", "select=gt(random(1)\\,0.6)", "-fps_mode", "vfr",
                    "-c:v", "libvpx", "-f", "webm", "-live", "1", source)
        with open(source, "rb") as handle:
            data = bytearray(handle.read())
        at = data.find(b"\x23\xe3\x83")
        if at >= 0:
            total = 4 + (data[at + 3] & 0x7f)
            data[at:at + total] = bytes([0xec, 0x80 | (total - 2)]) + bytes(total - 2)
        browser = self.path("browser.webm")
        with open(browser, "wb") as handle:
            handle.write(data)
        with av.open(browser) as container:
            self.assertIsNone(container.streams.video[0].average_rate)
            self.assertTrue(any(not frame.duration for frame in container.decode(video=0)))
        self.assertGreater(len(self.extract(browser)), 0)

    def test_damaged_audio_is_skipped_without_losing_the_rest(self):
        source = self.path("original.mp4")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=1:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=4",
                    "-c:v", "libx264", "-c:a", "aac", source)
        damaged = self.damage_packet(source, "audio", 4)
        samples = analysis._decode_audio(damaged, 4)
        self.assertGreater(len(samples), 16000)
        self.assertLessEqual(len(samples), 64000)
        self.assertGreater(len(self.extract(damaged)), 0)

    def test_exact_limit_with_audio_passes(self):
        source = self.path("exact.mp4")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=1:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=4",
                    "-c:v", "libx264", "-c:a", "aac", source)
        self.assertEqual(len(self.extract(source)), 4)
        self.assertLessEqual(len(analysis._decode_audio(source, 4)), 64000)

    def test_patched_webm_duration_cannot_hide_long_content(self):
        source = self.path("original.webm")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=15:d=4",
                    "-c:v", "libvpx", source)
        with open(source, "rb") as handle:
            data = bytearray(handle.read())
        at = data.find(b"\x44\x89\x88")
        self.assertGreater(at, 0)
        data[at + 3:at + 11] = struct.pack(">d", 1000.0)
        patched = self.path("patched.webm")
        with open(patched, "wb") as handle:
            handle.write(data)
        self.config["max_seconds"] = 2
        with self.assertRaises(analysis.AnalysisError) as caught:
            analysis._duration(patched, self.config, mock.Mock())
        self.assertEqual(caught.exception.reason, "too_long")
        frames = self.path("frames")
        os.mkdir(frames)
        with self.assertRaises(analysis.AnalysisError) as caught:
            analysis._extract(patched, frames, self.config, 4, mock.Mock())
        self.assertEqual(caught.exception.reason, "too_long")
        self.assertEqual(len(os.listdir(frames)), 3)

    def test_long_audio_is_rejected_without_transcription(self):
        source = self.path("long-audio.mp4")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=1:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=4.1",
                    "-c:v", "libx264", "-c:a", "aac", source)
        with self.assertRaises(analysis.AnalysisError) as caught:
            analysis._duration(source, self.config, mock.Mock())
        self.assertEqual(caught.exception.reason, "too_long")


if __name__ == "__main__":
    unittest.main()
