import json
import io
import errno
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import analysis


def packet(stream, pts, duration, frames=(), time_base=1):
    return types.SimpleNamespace(stream=stream, pts=pts, dts=pts, duration=duration,
                                 time_base=time_base, size=1, decode=lambda: frames)


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        self.config = {"timeout": 12, "max_pixels": 1000000, "max_seconds": 600}

    def test_probe_limits_input_protocol_and_demuxers(self):
        data = {"format": {"duration": "2.5"}, "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 640, "height": 480},
            {"codec_type": "audio"}]}
        with mock.patch.object(analysis, "_run", return_value=json.dumps(data).encode()) as run:
            video, has_audio = analysis.probe("input", self.config)
        self.assertNotIn("seconds", video)
        self.assertTrue(has_audio)
        args, timeout = run.call_args.args
        self.assertEqual(timeout, 12)
        self.assertEqual(args[args.index("-protocol_whitelist") + 1], "file")
        self.assertEqual(args[args.index("-format_whitelist") + 1], "mov,matroska,webm")

    def test_probe_ignores_malformed_and_misleading_duration(self):
        for duration in ("NaN", "not a number", "-1", "999999", None):
            data = {"format": {"duration": duration}, "streams": [
                {"codec_type": "video", "width": 10, "height": 20}]}
            with self.subTest(duration=duration), \
                    mock.patch.object(analysis, "_run", return_value=json.dumps(data).encode()):
                video, _ = analysis.probe("input", self.config)
            self.assertNotIn("seconds", video)

    def test_probe_refuses_missing_stream_and_limits(self):
        cases = [
            ({"streams": []}, "no_video_stream"),
            ({"streams": [{"codec_type": "video", "width": 1001, "height": 1000}]},
             "too_many_pixels"),
        ]
        for data, reason in cases:
            with self.subTest(reason=reason), \
                    mock.patch.object(analysis, "_run", return_value=json.dumps(data).encode()):
                with self.assertRaises(analysis.AnalysisError) as caught:
                    analysis.probe("input", self.config)
                self.assertEqual(caught.exception.reason, reason)

    def test_child_command_timeout_is_reported(self):
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("ffmpeg", 1)):
            with self.assertRaises(analysis.AnalysisError) as caught:
                analysis._run(["ffmpeg"], 1)
        self.assertEqual(caught.exception.reason, "timeout")
        process = mock.Mock(stdout=io.BytesIO(b""))
        process.wait.side_effect = [subprocess.TimeoutExpired("ffmpeg", 1), 0]
        with mock.patch.object(subprocess, "Popen", return_value=process), \
                self.assertRaises(analysis.AnalysisError) as caught:
            analysis._extract("input", ".", dict(self.config, threads=1, fps=1), 1, mock.Mock())
        self.assertEqual(caught.exception.reason, "timeout")
        process.kill.assert_called_once()

    def test_crop_reuse_overlap_and_minimum_size(self):
        self.assertEqual(analysis.overlap((0, 0, 100, 100), (0, 0, 100, 100)), 1)
        self.assertGreaterEqual(analysis.overlap((0, 0, 100, 100), (1, 0, 101, 100)), 0.9)
        self.assertLess(analysis.overlap((0, 0, 100, 100), (20, 0, 120, 100)), 0.9)
        image = mock.Mock(width=100, height=100)
        self.assertIsNone(analysis.crop_of(image, (0, 0, 23, 50)))
        analysis.crop_of(image, (10, 10, 50, 50))
        image.crop.assert_called_once_with((4, 4, 56, 56))

    def test_sampling_change_invalidates_index(self):
        self.assertNotEqual(analysis.index_version(1), analysis.index_version(2))

    def test_decoded_content_not_header_controls_duration(self):
        stream = types.SimpleNamespace(type="video", index=0, average_rate=1)
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.streams = [stream]
        av = types.SimpleNamespace(open=mock.Mock(return_value=container))
        config = dict(self.config, max_seconds=2)
        with mock.patch.dict(sys.modules, {"av": av}):
            container.demux.return_value = [packet(stream, i, 1) for i in range(2)]
            self.assertEqual(analysis._duration("input", config, mock.Mock()), 2)
            container.demux.return_value = [packet(stream, i, 1) for i in range(3)]
            with self.assertRaises(analysis.AnalysisError) as caught:
                analysis._duration("input", config, mock.Mock())
            self.assertEqual(caught.exception.reason, "too_long")
            container.demux.return_value = [packet(stream, 0, 1), packet(stream, 2, 1)]
            with self.assertRaises(analysis.AnalysisError) as caught:
                analysis._duration("input", config, mock.Mock())
            self.assertEqual(caught.exception.reason, "too_long")
        self.assertEqual(av.open.call_args.kwargs["options"], {
            "protocol_whitelist": "file", "format_whitelist": "mov,matroska,webm"})

    def test_audio_duration_overflow_fails_before_resampling(self):
        frame = types.SimpleNamespace(pts=0, samples=16001, sample_rate=16000)
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.demux.return_value = [packet(None, 0, 1, [frame])]
        resampler = mock.Mock()
        av = types.SimpleNamespace(open=mock.Mock(return_value=container),
                                   error=types.SimpleNamespace(InvalidDataError=ValueError),
                                   AudioResampler=mock.Mock(return_value=resampler))
        with mock.patch.dict(sys.modules, {"av": av, "numpy": mock.Mock()}), \
                self.assertRaises(analysis.AnalysisError) as caught:
            analysis._decode_audio("input", 1)
        self.assertEqual(caught.exception.reason, "too_long")
        resampler.resample.assert_not_called()

    def test_preflight_progress_advances_every_30_seconds_at_600_second_limit(self):
        stream = types.SimpleNamespace(type="video", index=0, average_rate=None)
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.streams = [stream]
        container.demux.return_value = [packet(stream, i, 30) for i in range(0, 600, 30)]
        av = types.SimpleNamespace(open=mock.Mock(return_value=container))
        with tempfile.TemporaryDirectory() as output, \
                mock.patch.dict(sys.modules, {"av": av}):
            progress = analysis._Progress(output)
            with mock.patch.object(progress, "write", wraps=progress.write) as writes:
                self.assertEqual(analysis._duration("input", self.config, progress), 600)
            values = [call.args[0] for call in writes.call_args_list]
            self.assertEqual(len(values), 20)
            self.assertGreater(values[0], 0)
            self.assertTrue(all(a < b for a, b in zip(values, values[1:])))
            self.assertEqual(values[-1], 25)
            with open(os.path.join(output, "progress.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), {"progress": 25})

    def test_duration_does_not_access_stream_after_container_closes(self):
        state = {"open": False}

        class Stream:
            @property
            def type(self):
                assert state["open"], "container is closed"
                return "video"

            @property
            def index(self):
                assert state["open"], "container is closed"
                return 0

        stream = Stream()
        container = mock.MagicMock()
        container.__enter__.side_effect = lambda: (state.update(open=True) or container)
        container.__exit__.side_effect = lambda *_: state.update(open=False)
        container.streams = [stream]
        container.demux.return_value = [packet(stream, 0, 1)]
        av = types.SimpleNamespace(open=mock.Mock(return_value=container))
        with mock.patch.dict(sys.modules, {"av": av}):
            self.assertEqual(analysis._duration("input", self.config, mock.Mock()), 1)
        self.assertFalse(state["open"])

    def test_audio_stream_extending_beyond_video_fails_even_without_transcript(self):
        video = types.SimpleNamespace(type="video", index=0, average_rate=1)
        audio = types.SimpleNamespace(type="audio", index=1)
        audio_frame = types.SimpleNamespace(samples=32001, sample_rate=16000, time_base=None, pts=None)
        packets = [packet(video, 0, 1), packet(audio, 0, 0, [audio_frame])]
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.streams = [video, audio]
        container.demux.return_value = packets
        av = types.SimpleNamespace(open=mock.Mock(return_value=container),
                                   error=types.SimpleNamespace(InvalidDataError=ValueError))
        with mock.patch.dict(sys.modules, {"av": av, "numpy": mock.Mock()}), \
                self.assertRaises(analysis.AnalysisError) as caught:
            analysis._duration("input", dict(self.config, max_seconds=2), mock.Mock())
        self.assertEqual(caught.exception.reason, "too_long")

    def test_extraction_progress_is_real_monotonic_and_atomic(self):
        process = mock.Mock()
        process.stdout = io.BytesIO(b"out_time_us=30000000\nout_time_us=60000000\n"
                                    b"out_time_us=45000000\n")
        process.returncode = 0
        with tempfile.TemporaryDirectory() as output:
            progress = analysis._Progress(output)
            values = []
            original_replace = os.replace
            def replace(source, target):
                original_replace(source, target)
                with open(target, encoding="utf-8") as handle:
                    values.append(json.load(handle)["progress"])
            with mock.patch.object(os, "replace", side_effect=replace), \
                    mock.patch.object(subprocess, "Popen", return_value=process) as popen:
                analysis._extract("input", output, dict(self.config, fps=1, threads=2), 120, progress)
            self.assertEqual(values, sorted(values))
            self.assertGreater(values[1], values[0])
            with open(os.path.join(output, "progress.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), {"progress": 50})
            args = popen.call_args.args[0]
            self.assertNotIn("-t", args)
            self.assertEqual(args[args.index("-frames:v") + 1], "601")
            progress.write(1000)
            progress.write(-1)
            with open(os.path.join(output, "progress.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), {"progress": 99})
            self.assertFalse(os.path.exists(os.path.join(output, "progress.json.tmp")))

    def test_failed_result_diagnostic_excludes_message_and_paths(self):
        with tempfile.TemporaryDirectory() as output, \
                mock.patch.object(analysis, "analyse", side_effect=ValueError("private path")), \
                mock.patch("sys.stderr") as stderr:
            code = analysis.main(["analysis", "input", output, "{}"])
            with open(os.path.join(output, "result.json"), encoding="utf-8") as handle:
                result = json.load(handle)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "internal")
        self.assertEqual(result["diagnostic"]["type"], "ValueError")
        self.assertRegex(result["diagnostic"]["location"], r"^[\w.]+:\d+$")
        self.assertNotIn("private", json.dumps(result))
        line = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertTrue(line.startswith("VIDEO_FAILURE "))
        self.assertEqual(json.loads(line.removeprefix("VIDEO_FAILURE ")),
                         {"reason": "internal", "diagnostic": result["diagnostic"]})
        self.assertNotIn("private", line)

    def test_result_write_failure_reports_overriding_sanitized_diagnostic(self):
        error = OSError(errno.ENOSPC, "private path")
        for analysis_failure in (False, True):
            with self.subTest(analysis_failure=analysis_failure), \
                    mock.patch.object(analysis, "analyse") as analyse, \
                    mock.patch("builtins.open", side_effect=error), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                if analysis_failure:
                    analyse.side_effect = analysis.AnalysisError("too_long")
                else:
                    analyse.return_value = {"transcript": "off"}
                self.assertEqual(analysis.main(["analysis", "private", "private", "{}"]), 1)
            lines = stderr.getvalue().splitlines()
            self.assertEqual(len(lines), 2 if analysis_failure else 1)
            diagnostics = []
            for line in lines:
                self.assertTrue(line.startswith("VIDEO_FAILURE "))
                diagnostics.append(json.loads(line[len("VIDEO_FAILURE "):]))
                self.assertNotIn("private", line)
            if analysis_failure:
                self.assertEqual(diagnostics[0]["reason"], "too_long")
            self.assertEqual(diagnostics[-1]["reason"], "no_space")
            self.assertEqual(diagnostics[-1]["diagnostic"]["type"], "OSError")
            self.assertRegex(diagnostics[-1]["diagnostic"]["location"], r"^[\w.]+:\d+$")

    def test_audio_decode_restricts_input_and_flushes_resampler(self):
        frame = types.SimpleNamespace(pts=123, samples=2, sample_rate=16000)
        first = mock.Mock()
        first.samples = 1
        first.to_ndarray.return_value.tobytes.return_value = b"\x01\x00"
        last = mock.Mock()
        last.samples = 1
        last.to_ndarray.return_value.tobytes.return_value = b"\x02\x00"
        resampler = mock.Mock()
        resampler.resample.side_effect = [[first], [last]]
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.demux.return_value = [packet(None, 0, 1, [frame])]
        av = types.SimpleNamespace(AudioResampler=mock.Mock(return_value=resampler),
                                   open=mock.Mock(return_value=container),
                                   error=types.SimpleNamespace(InvalidDataError=ValueError))
        float_samples = mock.MagicMock()
        numpy = types.SimpleNamespace(frombuffer=mock.Mock())
        numpy.frombuffer.return_value.astype.return_value = float_samples
        with mock.patch.dict(sys.modules, {"av": av, "numpy": numpy}):
            samples = analysis._decode_audio("input", 0.000125)
        av.open.assert_called_once_with("input", options={
            "protocol_whitelist": "file", "format_whitelist": "mov,matroska,webm"})
        av.AudioResampler.assert_called_once_with(format="s16", layout="mono", rate=16000)
        container.demux.assert_called_once_with(audio=0)
        self.assertIsNone(frame.pts)
        self.assertEqual(resampler.resample.call_args_list, [mock.call(frame), mock.call(None)])
        numpy.frombuffer.assert_called_once_with(b"\x01\x00\x02\x00", dtype="<i2")
        self.assertIs(samples, float_samples.__truediv__.return_value)

    def test_audio_resampler_flush_cannot_exceed_limit(self):
        frame = types.SimpleNamespace(pts=0, samples=1, sample_rate=16000)
        output = mock.Mock(samples=1)
        output.to_ndarray.return_value.tobytes.return_value = b"\x01\x00"
        resampler = mock.Mock()
        resampler.resample.side_effect = [[output], [output]]
        container = mock.MagicMock()
        container.__enter__.return_value = container
        container.demux.return_value = [packet(None, 0, 1, [frame])]
        av = types.SimpleNamespace(open=mock.Mock(return_value=container),
                                   error=types.SimpleNamespace(InvalidDataError=ValueError),
                                   AudioResampler=mock.Mock(return_value=resampler))
        with mock.patch.dict(sys.modules, {"av": av}), \
                self.assertRaises(analysis.AnalysisError) as caught:
            analysis._decode_audio("input", 0.0000625)
        self.assertEqual(caught.exception.reason, "too_long")

    def test_sentences_invented_for_noise_are_not_speech(self):
        def segment(text, logprob):
            return types.SimpleNamespace(start=0, end=1, text=text, avg_logprob=logprob)
        model = mock.Mock()
        whisper = types.SimpleNamespace(WhisperModel=mock.Mock(return_value=model))
        config = {"max_seconds": 600, "threads": 1}
        for segments, expected in (
                ([segment("Thank you.", -0.81)], ("none", None, [])),
                ([segment("Hello.", -0.32), segment("Thank you.", -0.81)],
                 ("ready", "en", [{"start": 0, "end": 1, "text": "Hello."}]))):
            model.transcribe.return_value = (iter(segments), types.SimpleNamespace(language="en"))
            with mock.patch.dict(sys.modules, {"faster_whisper": whisper}), \
                    mock.patch.object(analysis, "_decode_audio", return_value=[]):
                self.assertEqual(expected, analysis._transcribe("in", "out", config, "auto",
                                                                mock.Mock(), 1))

    def test_speech_failure_keeps_visual_result_without_logging_contents(self):
        onnxruntime = types.SimpleNamespace(disable_telemetry_events=mock.Mock())
        with tempfile.TemporaryDirectory() as output, \
                mock.patch.dict(sys.modules, {"onnxruntime": onnxruntime}), \
                mock.patch.object(analysis, "probe", return_value=({"seconds": 1}, True)), \
                mock.patch.object(analysis, "_duration", return_value=1), \
                mock.patch.object(analysis, "_visual", return_value=(1, [])), \
                mock.patch.object(analysis, "_transcribe", side_effect=ValueError("private")), \
                mock.patch("sys.stderr") as stderr:
            result = analysis.analyse("input", output, {"fps": 1, "transcript": "on"})
        self.assertEqual(result["transcript"], "failed")
        self.assertEqual(result["thumbs"], 1)
        self.assertNotIn("private", str(stderr.write.call_args_list))
        self.assertEqual(result["transcript_diagnostic"]["type"], "ValueError")
        self.assertNotIn("private", json.dumps(result["transcript_diagnostic"]))

    def test_stationary_crop_is_embedded_once_but_indexed_at_each_moment(self):
        image = mock.Mock(width=100, height=100)
        image.convert.return_value = image
        image.copy.return_value = mock.Mock()
        opened = mock.MagicMock()
        opened.__enter__.return_value = image
        encoder = mock.Mock()
        encoder.images.side_effect = lambda images: [[1.0, 0.0] for _ in images]
        found = types.SimpleNamespace(xyxy=[[0, 0, 50, 50]], class_id=[1])
        detector = mock.Mock()
        detector.predict.return_value = found
        numpy = types.SimpleNamespace(asarray=lambda value, **kw: value, savez=mock.Mock())
        modules = {"numpy": numpy, "torch": mock.Mock(),
                   "PIL": types.SimpleNamespace(Image=types.SimpleNamespace(open=lambda _: opened)),
                   "rfdetr": types.SimpleNamespace(RFDETRSmall=lambda **_: detector)}
        with tempfile.TemporaryDirectory() as output, mock.patch.dict(sys.modules, modules), \
                mock.patch.object(analysis, "_extract"), \
                mock.patch.object(analysis, "_names", return_value={1: "person"}), \
                mock.patch.object(analysis, "ImageEncoder", return_value=encoder), \
                mock.patch.object(os, "listdir", return_value=["1.jpg", "2.jpg", "3.jpg"]):
            count, labels = analysis._visual("input", output, {"threads": 10, "fps": 1, "timeout": 12,
                                                               "max_pixels": 1000000},
                                              3, mock.Mock())
        self.assertEqual(count, 3)
        self.assertEqual(encoder.images.call_count, 2)
        self.assertEqual(len(encoder.images.call_args_list[1].args[0]), 1)
        saved = numpy.savez.call_args.kwargs
        self.assertEqual(saved["crop_times"], [0, 1, 2])
        self.assertEqual(len(saved["crop_vectors"]), 3)
        self.assertEqual(labels[0]["max_at_once"], 1)


if __name__ == "__main__":
    unittest.main()
