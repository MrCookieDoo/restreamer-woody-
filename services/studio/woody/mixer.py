"""Mix 20 ms stereo PCM blocks. Privacy changes also invalidate delayed audio."""

import time

import numpy as np

from .media import read_audio


class Mixer:
    def __init__(self, controller):
        self.control = controller
        self.delays = {}
        self.meters = {}
        self.epoch = None
        self.sample_time = 0

    def block(self, engine, number):
        c = self.control
        p = c.data["program"]
        epoch = (c.privacy, p.get("take_id"), engine.epoch)
        if epoch != self.epoch:
            self.delays.clear()
            self.epoch = epoch
            self.sample_time = (
                number - round((time.monotonic() - engine.renderer.started) * 50)
                if engine.renderer.take == p.get("take_id")
                else number
            )
        if p["safe"]:
            self.meters = {}
            return engine.silence
        doc = c.document()
        alert = c.alerts.active(p)
        mix = np.zeros((960, 2), np.float32)
        meters = {}
        visible = {l["source"]: l for l in doc["layers"] if l["visible"] and l["opacity"] > 0}
        used = set()
        for track in doc["tracks"]:
            source = track["source"]
            key = c.audio_camera() if source == "main" else source
            if not key or key in used or track["mute"] or key not in visible:
                continue
            used.add(key)
            if key in c.data["cameras"]:
                if not c.available(key):
                    continue
                block = np.frombuffer(engine._take_audio(key), dtype="<i2").reshape(-1, 2).astype(np.float32)
            elif c.data["assets"].get(key, {}).get("audio"):
                block = read_audio(c.store.media, key, (number - self.sample_time) / 50, visible[key]["loop"])
            else:
                continue
            delay = track["delay"] * 48
            if delay:
                queue = self.delays.get(key)
                if queue is None or len(queue) != delay:
                    queue = np.zeros((delay, 2), np.float32)
                combined = np.concatenate([queue, block])
                block = combined[:960]
                self.delays[key] = combined[960:]
            block *= track["gain"] * (0.25 if alert and track["duck"] else 1)
            meters[source] = round(float(np.max(np.abs(block))) / 32768, 3)
            mix += block
        self.delays = {k: v for k, v in self.delays.items() if k in used}
        if alert and alert["style"]["sound"]:
            mix += (
                read_audio(c.store.media, alert["style"]["sound"], time.monotonic() - alert["start"], False)
                * alert["style"]["volume"]
            )
        peak = float(np.max(np.abs(mix)))
        if peak > 32767:
            mix *= 32767 / peak
        self.meters = dict(meters, master=round(min(1, peak / 32768), 3))
        return mix.astype("<i2").tobytes()
