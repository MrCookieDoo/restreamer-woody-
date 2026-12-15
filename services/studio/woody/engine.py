"""Persistent, clocked program output with independent, reconnecting camera pipelines.

The GLib thread owns pipeline mutations; streaming callbacks copy bounded raw
payloads. Each output tick rechecks privacy, including during audio transitions.
"""

import threading
import time
from collections import deque

import cv2

from .mixer import Mixer
from .render import Renderer


class NullEngine:
    """Explicit control-only mode for API tests; never pretends to send video."""

    def __init__(self, controller, **kwargs):
        self.controller = controller

    def start(self):
        pass

    def stop(self):
        pass

    def status(self):
        return {"mode": "control-only", "state": "disabled", "frames": 0}


class GstEngine:
    def __init__(self, controller, output_uri="", test_output=False, allow_test=False, encoder="x264"):
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import GLib, Gst

        Gst.init(None)
        self.Gst, self.GLib = Gst, GLib
        required = [
            "appsrc",
            "appsink",
            "uridecodebin",
            "videoconvert",
            "videoscale",
            "videorate",
            "audioconvert",
            "audioresample",
        ]
        if not test_output:
            encoding = {"x264": "x264enc", "vaapi": "vah264enc", "nvenc": "nvh264enc"}
            if encoder not in encoding:
                raise RuntimeError("Unsupported Woody encoder")
            required += [encoding[encoder], "h264parse", "audiorate", "avenc_aac", "aacparse", "flvmux", "rtmpsink"]
        missing = [name for name in required if not Gst.ElementFactory.find(name)]
        if missing:
            raise RuntimeError("Missing GStreamer plugins: " + ", ".join(missing))
        self.controller = controller
        self.output_uri, self.test_output, self.allow_test = output_uri, test_output, allow_test
        self.encoder = encoder
        self.width, self.height, self.fps = 1280, 720, 25
        self.cameras, self.sources, self.slates = {}, {}, {}
        self.output = None
        self.loop = GLib.MainLoop()
        self.frames = self.audio_frames = self.restarts = 0
        self.output_frames = 0
        self.output_times = deque(maxlen=100)
        self.video_cache = {}
        self.started = self.last_frame = 0
        self.output_state = "starting"
        self.renderer = Renderer(controller, self, 1920)
        self.mixer = Mixer(controller)
        self.render_errors = 0
        self.black = bytes([16]) * (self.width * self.height) + bytes([128]) * (self.width * self.height // 2)
        self.silence = bytes(960 * 2 * 2)
        self.output_retry = 0
        self.stopping = False

    def status(self):
        times = tuple(self.output_times)
        age = time.monotonic() - times[-1] if times else None
        actual_fps = (
            (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] and age < 1 else 0
        )
        return {
            "mode": "gstreamer",
            "state": self.output_state,
            "frames": self.frames,
            "restarts": self.restarts,
            "uptime": round(time.monotonic() - self.started) if self.started else 0,
            "fps": self.fps,
            "encoder": self.encoder,
            "meters": self.mixer.meters,
            "render_errors": self.render_errors,
            "output_frames": self.output_frames,
            "output_fps": round(actual_fps, 1),
            "output_age_seconds": round(age, 1) if age is not None else None,
        }

    def start(self):
        self.thread = threading.Thread(target=self._run, name="woody-gstreamer", daemon=True)
        self.thread.start()

    def _run(self):
        self.started = time.monotonic()
        self._start_output()
        self._maintenance()
        self.GLib.timeout_add(5, self._video_tick)
        self.GLib.timeout_add(20, self._audio_tick)
        self.GLib.timeout_add(500, self._maintenance)
        self.loop.run()

    def _start_output(self):
        Gst = self.Gst
        if self.output:
            self.output.get_bus().remove_signal_watch()
            self.output.set_state(Gst.State.NULL)
        if self.test_output:
            tail = "videoconvert ! video/x-raw,format=I420 ! appsink name=probe emit-signals=true max-buffers=1 drop=true sync=false"
            audio_tail = "appsink name=audio_probe emit-signals=true max-buffers=1 drop=true sync=false"
        else:
            encoders = {
                "x264": "x264enc tune=zerolatency speed-preset=superfast threads=2 bitrate=6000 key-int-max=50 bframes=0",
                "vaapi": "vah264enc bitrate=6000 key-int-max=50",
                "nvenc": "nvh264enc bitrate=6000 gop-size=50 bframes=0",
            }
            if self.encoder not in encoders:
                raise RuntimeError("Unsupported video encoder")
            pixel_format = "I420" if self.encoder == "x264" else "NV12"
            tail = f"videoconvert ! video/x-raw,format={pixel_format} ! {encoders[self.encoder]} ! h264parse name=encoded ! queue ! mux. flvmux name=mux streamable=true enforce-increasing-timestamps=false ! rtmpsink name=publish sync=false"
            audio_tail = "audiorate ! audioconvert ! avenc_aac bitrate=128000 ! aacparse ! queue ! mux."
        pipeline = [
            'appsrc name=video is-live=true format=time block=false max-buffers=2 leaky-type=downstream caps="video/x-raw,format=I420,width=1920,height=1080,framerate=25/1,pixel-aspect-ratio=1/1,interlace-mode=progressive" ! queue max-size-buffers=2 leaky=downstream ! '
            + tail
        ]
        pipeline.append(
            'appsrc name=audio is-live=true format=time block=false max-buffers=5 leaky-type=downstream caps="audio/x-raw,format=S16LE,rate=48000,channels=2,layout=interleaved" ! queue max-size-buffers=5 max-size-bytes=0 max-size-time=0 leaky=downstream ! '
            + audio_tail
        )
        try:
            self.output = Gst.parse_launch(" ".join(pipeline))
            if self.test_output:
                self.output.get_by_name("probe").connect("new-sample", self._probe)
                self.output.get_by_name("audio_probe").connect("new-sample", self._probe_audio)
            else:
                self.output.get_by_name("publish").set_property("location", self.output_uri)
                self.output.get_by_name("encoded").get_static_pad("src").add_probe(
                    Gst.PadProbeType.BUFFER, self._encoded
                )
            self.output_times.clear()
            self.video = self.output.get_by_name("video")
            self.audio = self.output.get_by_name("audio")
            bus = self.output.get_bus()
            bus.add_signal_watch()
            bus.connect("message", self._output_message)
            self.video_number = self.audio_number = 0
            self.epoch = time.monotonic()
            self.output.set_state(Gst.State.PLAYING)
            self.output_state = "starting"
        except Exception:
            self.output_state = "error"
            self.output_retry = time.monotonic() + 3

    def _probe(self, sink):
        sample = sink.emit("pull-sample")
        self.last_sample = sample
        self._record_output()
        return self.Gst.FlowReturn.OK

    def _record_output(self):
        self.output_frames += 1
        self.output_times.append(time.monotonic())

    def _encoded(self, pad, info):
        # Count completed H.264 frames, rather than appsrc submissions. Core
        # remains the authority for whether those frames reached its receiver.
        self._record_output()
        return self.Gst.PadProbeReturn.OK

    def _probe_audio(self, sink):
        sample = sink.emit("pull-sample")
        buffer = sample.get_buffer()
        self.last_audio = buffer.extract_dup(0, buffer.get_size())
        return self.Gst.FlowReturn.OK

    def _output_message(self, bus, message):
        if message.type in (self.Gst.MessageType.ERROR, self.Gst.MessageType.EOS):
            self.output_state = "error"
            self.output_retry = time.monotonic() + 3
        elif message.type == self.Gst.MessageType.STATE_CHANGED and message.src == self.output:
            if message.parse_state_changed()[1] == self.Gst.State.PLAYING:
                self.output_state = "running"

    def _create_camera(self, cid, uri):
        Gst = self.Gst
        self.controller.set_health(cid, "connecting")
        camera = {
            "pipeline": None,
            "uri": uri,
            "frame": None,
            "last": 0,
            "since": 0,
            "started": time.monotonic(),
            "audio": bytearray(),
            "audio_last": 0,
            "lock": threading.RLock(),
            "retry": 0,
            "error": False,
            "reason": "",
        }
        self.cameras[cid] = camera
        # The output clock already repeats the latest image. Duplicating a
        # 5/15fps input to 25fps here wastes scaling/copying work per camera.
        video = "queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream ! videorate drop-only=true max-rate=25 ! videoconvert ! videoscale add-borders=true ! video/x-raw,format=I420,width=1280,height=720,pixel-aspect-ratio=1/1,interlace-mode=progressive ! appsink name=frames emit-signals=true max-buffers=1 drop=true sync=true async=false"
        audio = "queue max-size-buffers=5 max-size-bytes=0 max-size-time=0 leaky=downstream ! audioconvert ! audioresample ! audio/x-raw,format=S16LE,channels=2,rate=48000,layout=interleaved ! appsink name=sound emit-signals=true max-buffers=5 drop=true sync=true async=false"
        try:
            if uri.startswith("test://"):
                if not self.allow_test:
                    raise ValueError("Synthetic sources disabled")
                number = int(uri.split("//")[1]) % 24
                pipeline = Gst.parse_launch(
                    f"videotestsrc is-live=true pattern={number} ! {video} audiotestsrc is-live=true wave=sine freq={220 + number * 30} ! {audio}"
                )
            else:
                pipeline = Gst.Pipeline.new(None)
                decode = Gst.ElementFactory.make("uridecodebin", None)
                decode.set_property("uri", uri)
                decode.connect("source-setup", self._source_setup)
                decode.connect("deep-element-added", self._decoder_added)
                vbin = Gst.parse_bin_from_description(video, True)
                abin = Gst.parse_bin_from_description(audio, True)
                pipeline.add(decode)
                pipeline.add(vbin)
                pipeline.add(abin)

                def pad_added(element, pad):
                    caps = pad.get_current_caps() or pad.query_caps(None)
                    kind = caps.get_structure(0).get_name()
                    target = vbin if kind.startswith("video/") else abin if kind.startswith("audio/") else None
                    if target and not target.get_static_pad("sink").is_linked():
                        pad.link(target.get_static_pad("sink"))

                decode.connect("pad-added", pad_added)
            camera["pipeline"] = pipeline
            pipeline.get_by_name("frames").connect("new-sample", self._frame, cid)
            pipeline.get_by_name("sound").connect("new-sample", self._sound, cid)
            bus = pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message", self._camera_message, cid)
            pipeline.set_state(Gst.State.PLAYING)
        except Exception:
            camera["error"] = True
            camera["retry"] = time.monotonic() + 3
            camera["reason"] = "pipeline-error"
            self.controller.set_health(cid, "error", reason=camera["reason"])

    def _source_setup(self, decode, source):
        # RTSP over TCP avoids lost UDP fragments on typical camera networks.
        if source.find_property("protocols"):
            source.set_property("protocols", 4)
        if source.find_property("latency"):
            source.set_property("latency", 200)
        if source.find_property("tcp-timeout"):
            source.set_property("tcp-timeout", 5000000)

    def _decoder_added(self, decode, parent, element):
        factory = element.get_factory()
        if (
            factory
            and "Decoder/Video" in (factory.get_metadata("klass") or "")
            and element.find_property("max-threads")
        ):
            # Auto mode can create a CPU-sized worker pool for every camera.
            element.set_property("max-threads", 2)

    def _frame(self, sink, cid):
        sample = sink.emit("pull-sample")
        camera = self.cameras.get(cid)
        if camera and sample:
            now = time.monotonic()
            with camera["lock"]:
                if now - camera["last"] > 2:
                    camera["since"] = now
                # Pipeline-local GstVideoMeta and pool references must not travel
                # into a different pipeline. Retain only immutable I420 bytes.
                buffer = sample.get_buffer()
                camera["frame"], camera["last"] = buffer.extract_dup(0, buffer.get_size()), now
        return self.Gst.FlowReturn.OK

    def _sound(self, sink, cid):
        sample = sink.emit("pull-sample")
        camera = self.cameras.get(cid)
        if camera and sample:
            buffer = sample.get_buffer()
            with camera["lock"]:
                camera["audio"].extend(buffer.extract_dup(0, buffer.get_size()))
                # At most 200ms; all non-selected camera audio is still drained.
                del camera["audio"][:-38400]
                camera["audio_last"] = time.monotonic()
        return self.Gst.FlowReturn.OK

    def _camera_message(self, bus, message, cid):
        if message.type in (self.Gst.MessageType.ERROR, self.Gst.MessageType.EOS):
            camera = self.cameras.get(cid)
            if camera:
                camera["error"], camera["retry"] = True, time.monotonic() + 3
                camera["reason"] = (
                    "stream-ended"
                    if message.type == self.Gst.MessageType.EOS
                    else self._source_error_reason(message)
                )
                self.controller.set_health(cid, "error", reason=camera["reason"])

    def _source_error_reason(self, message):
        # Never expose the raw error/debug strings: they can contain credentials.
        error, debug = message.parse_error()
        if "not-negotiated" in (debug or ""):
            return "format-error"
        if "resource" in error.domain:
            if error.code == int(self.Gst.ResourceError.NOT_AUTHORIZED):
                return "authentication-error"
            if error.code == int(self.Gst.ResourceError.NOT_FOUND):
                return "source-not-found"
            return "connection-error"
        if "stream" in error.domain:
            if error.code == int(self.Gst.StreamError.CODEC_NOT_FOUND):
                return "decoder-missing"
            return "decode-error"
        return "pipeline-error"

    def _maintenance(self):
        if self.stopping:
            return False
        sources = self.controller.sources()
        self.slates = self.controller.store.slate_frames()
        for cid in list(self.cameras):
            camera = self.cameras[cid]
            if cid not in sources or sources[cid] != camera["uri"]:
                self._remove_camera(cid)
        now = time.monotonic()
        for cid, uri in sources.items():
            if cid not in self.cameras:
                self._create_camera(cid, uri)
                continue
            camera = self.cameras[cid]
            with camera["lock"]:
                age = now - camera["last"]
                online = age <= 2 and now - camera["since"] >= 3 and not camera["error"]
                warming = not camera["last"] and now - camera["started"] < 30
                state = (
                    "online"
                    if online
                    else "error"
                    if camera["error"]
                    else "connecting"
                    if age <= 2 or warming
                    else "offline"
                )
                reason = camera["reason"] if camera["error"] else "" if online else "waiting-for-frames"
                self.controller.set_health(cid, state, now - camera["audio_last"] < 1, reason=reason)
                # HTTP/HLS sources may need several segments before their first
                # decoded frame. Do not restart them during that initial buffer.
                stalled = age > 8 if camera["last"] else now - camera["started"] > 30
            if (camera["error"] and now >= camera["retry"]) or stalled:
                self._remove_camera(cid)
                self._create_camera(cid, uri)
        last = self.output_times[-1] if self.output_times else getattr(self, "epoch", now)
        if self.output_state != "error" and now - last > 10:
            self.output_state = "error"
            self.output_retry = now
        if self.output_state == "error" and now >= self.output_retry:
            self.restarts += 1
            self._start_output()
        return True

    def _remove_camera(self, cid):
        camera = self.cameras.pop(cid, None)
        if camera and camera["pipeline"]:
            bus = camera["pipeline"].get_bus()
            bus.remove_signal_watch()
            camera["pipeline"].set_state(self.Gst.State.NULL)

    def _buffer(self, data, number, duration):
        buffer = self.Gst.Buffer.new_allocate(None, len(data), None)
        buffer.fill(0, data)
        buffer.pts = buffer.dts = number * duration
        buffer.duration = duration
        return buffer

    def _video_buffer(self, data, number, duration, used):
        key = id(data)
        used.add(key)
        if key not in self.video_cache:
            self.video_cache[key] = (data, self._buffer(data, 0, duration))
        original = self.video_cache[key][1]
        # New timestamps on an independent buffer header; immutable pixel memory
        # can be shared. No camera-pipeline metadata or buffer pool crosses over.
        buffer = original.copy_region(self.Gst.BufferCopyFlags.MEMORY, 0, original.get_size())
        buffer.pts = buffer.dts = number * duration
        buffer.duration = duration
        return buffer

    def _running_time(self):
        # PLAYING/preroll may complete after pipeline construction, particularly
        # while camera decoders are starting. Wall time since construction can
        # put frames seconds into the future, delaying a privacy mask or slate.
        clock = self.output.get_clock()
        base = self.output.get_base_time()
        if clock is None or base in (0, self.Gst.CLOCK_TIME_NONE):
            return None
        return max(0, clock.get_time() - base)

    def _video_tick(self):
        if self.stopping:
            return False
        if not self.output or self.output_state == "error":
            return True
        running = self._running_time()
        if running is None:
            return True
        number = running * self.fps // self.Gst.SECOND
        if number < self.video_number:
            return True
        now = time.monotonic()
        duration = self.Gst.SECOND // self.fps
        epoch = self.controller.privacy
        try:
            pixels = cv2.cvtColor(self.renderer.render(), cv2.COLOR_BGR2YUV_I420).tobytes()
        except Exception:
            self.render_errors += 1
            pixels = None
        with self.controller.lock:
            if pixels is None or epoch != self.controller.privacy:
                pixels = bytes([16]) * (1920 * 1080) + bytes([128]) * (960 * 1080)
            self.video.emit("push-buffer", self._buffer(pixels, number, duration))
        self.video_number = number + 1
        self.frames += 1
        self.last_frame = now
        return True

    def _take_audio(self, cid):
        camera = self.cameras.get(cid)
        if not camera:
            return self.silence
        with camera["lock"]:
            if time.monotonic() - camera["audio_last"] > 0.3:
                return self.silence
            data = bytes(camera["audio"][: len(self.silence)])
            del camera["audio"][: len(self.silence)]
            return data.ljust(len(self.silence), b"\0")

    def _audio_tick(self):
        if self.stopping:
            return False
        if not self.output or self.output_state == "error":
            return True
        running = self._running_time()
        if running is None:
            return True
        target = running * 50 // self.Gst.SECOND
        # GLib callbacks may run late under load. Emit all missing 20ms blocks,
        # rather than handing the AAC encoder a discontinuous sample clock.
        self.audio_number = max(self.audio_number, target - 10)
        while self.audio_number <= target:
            self._audio_block(self.audio_number)
            self.audio_number += 1
        return True

    def _audio_block(self, number):
        with self.controller.lock:
            try:
                data = self.mixer.block(self, number)
            except Exception:
                self.render_errors += 1
                data = self.silence
            self.audio.emit("push-buffer", self._buffer(data, number, self.Gst.SECOND // 50))
        self.audio_frames += 1

    def stop(self):
        self.stopping = True

        def shutdown():
            for cid in list(self.cameras):
                self._remove_camera(cid)
            if self.output:
                self.output.set_state(self.Gst.State.NULL)
            self.loop.quit()
            return False

        self.GLib.idle_add(shutdown)
        self.thread.join(timeout=10)
