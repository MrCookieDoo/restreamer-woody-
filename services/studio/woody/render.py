"""One output canvas and an independent on-demand preview, sharing camera frames."""

import copy
import time
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

cv2.setNumThreads(1)
ZONE = ZoneInfo("Europe/Amsterdam")


def color(value):
    return tuple(bytes.fromhex(value[1:])[::-1])


@lru_cache(maxsize=32)
def glyphs(text, size, font, ink):
    face = ImageFont.truetype("DejaVu" + font + ".ttf", size)
    box = face.getbbox(text)
    image = Image.new("RGBA", (max(1, min(4096, box[2] - box[0])), max(1, box[3] - box[1])))
    ImageDraw.Draw(image).text((-box[0], -box[1]), text, font=face, fill=ink)
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGBA2BGRA)


@lru_cache(maxsize=8)
def picture(path):
    return cv2.imread(str(path), cv2.IMREAD_UNCHANGED)


def blend(target, pixels, opacity=1):
    if pixels.shape[2] == 3:
        if opacity == 1:
            target[:] = pixels
        else:
            cv2.addWeighted(target, 1 - opacity, pixels, opacity, 0, dst=target)
    else:
        alpha = pixels[:, :, 3]
        if opacity != 1:
            alpha = cv2.convertScaleAbs(alpha, alpha=opacity)
        mask = cv2.cvtColor(alpha, cv2.COLOR_GRAY2BGR)
        rgb = cv2.cvtColor(pixels, cv2.COLOR_BGRA2BGR)
        cv2.add(
            cv2.multiply(target, cv2.bitwise_not(mask), scale=1 / 255),
            cv2.multiply(rgb, mask, scale=1 / 255),
            dst=target,
        )


def place(target, image, fit="contain", opacity=1, crop=(0, 0, 0, 0)):
    if image is None or not target.size:
        return
    h, w = target.shape[:2]
    ih, iw = image.shape[:2]
    l, t, r, b = crop
    image = image[
        int(t * ih) : max(int(t * ih) + 1, round((1 - b) * ih)),
        int(l * iw) : max(int(l * iw) + 1, round((1 - r) * iw)),
    ]
    ih, iw = image.shape[:2]
    if fit == "cover":
        s = max(w / iw, h / ih)
        x, y = int((iw - w / s) / 2), int((ih - h / s) / 2)
        image = image[y : ih - y, x : iw - x]
    if fit == "contain":
        s = min(w / iw, h / ih)
        tw, th = max(1, round(iw * s)), max(1, round(ih * s))
        x, y = (w - tw) // 2, (h - th) // 2
        target = target[y : y + th, x : x + tw]
        w, h = tw, th
    if image.shape[:2] != (h, w):
        image = cv2.resize(image, (w, h))
    blend(target, image, opacity)


def transition(old, new, effect, t):
    if effect == "fade":
        return cv2.addWeighted(old, 1 - t, new, t, 0)
    if effect == "black":
        return cv2.convertScaleAbs(old if t < 0.5 else new, alpha=abs(2 * t - 1))
    if effect == "horizontal":
        n = round(new.shape[1] * t)
        new[:, n:] = old[:, n:]
    if effect == "vertical":
        n = round(new.shape[0] * t)
        new[n:] = old[n:]
    return new


def caption(layer, elapsed, data):
    kind = layer["kind"]
    text = layer["text"]
    if kind == "clock":
        try:
            return datetime.now(ZONE).strftime(text or "%d-%m-%Y  %H:%M:%S")[:200]
        except ValueError:
            return ""
    if kind == "countdown":
        left = max(0, layer["interval"] - int(elapsed))
        return f"{text} {left // 60:02}:{left % 60:02}"
    k = layer["category"]
    if kind == "goal":
        return f"{text} {layer['start'] + data['totals'].get(k, 0)} / {layer['target']}"
    if kind == "latest":
        return text + " " + data["latest"].get(k, "—")
    if kind == "weather":
        return text + " " + data.get("weather", "—")
    return text


def rect(canvas, layer):
    h, w = canvas.shape[:2]
    x, y = round(layer["x"] * w), round(layer["y"] * h)
    return canvas[y : y + round(layer["h"] * h), x : x + round(layer["w"] * w)]


class Renderer:
    def __init__(self, controller, engine, width):
        self.control = controller
        self.engine = engine
        self.width = width
        self.height = width * 9 // 16
        self.scale = width / 1920
        self.root = controller.store.media
        self.movies = {}
        self.last = self.before = None
        self.take = None
        self.started = time.monotonic()
        self.privacy = None

    def movie(self, key, elapsed, loop):
        if key not in self.movies:
            cap = cv2.VideoCapture(str(self.root / (key + ".mp4")), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
            self.movies[key] = (cap, -1, None)
        cap, previous, frame = self.movies[key]
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        index = int(elapsed * 25)
        if not total or (not loop and index >= total):
            return None
        index %= total
        if index != previous:
            if index != previous + 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            _, frame = cap.read()
            self.movies[key] = (cap, index, frame)
        return frame

    def draw(self, canvas, layer, elapsed, data, frames, slates, border):
        kind = layer["kind"]
        opacity = layer["opacity"]
        if not layer["visible"] or not opacity or kind == "audio":
            return
        pos = layer
        if layer["animation"] == "fade":
            opacity *= min(1, elapsed * 2)
        elif layer["animation"] == "slide":
            pos = dict(layer, x=layer["x"] + max(0, 1 - elapsed * 2) * (1 - layer["x"]))
        area = rect(canvas, pos)
        if not area.size:
            return
        key = layer["source"]
        if kind == "color":
            if opacity == 1:
                area[:] = color(layer["color"])
            else:
                fill = np.empty_like(area)
                fill[:] = color(layer["color"])
                blend(area, fill, opacity)
            return
        if kind == "camera":
            raw = frames.get(key)
            slate = slates.get(key)
            if border:
                cv2.rectangle(
                    area,
                    (0, 0),
                    (area.shape[1] - 1, area.shape[0] - 1),
                    color(data["border_color"]),
                    border * 2 - 1,
                )
                area = area[border:-border, border:-border]
            if not area.size:
                return
            if raw or slate:
                # Downsample planes before color conversion for small panels.
                yuv = np.frombuffer(raw or slate, np.uint8).reshape(1080, 1280)
                if area.shape[1] <= 640 and area.shape[0] <= 360 and not any(layer["crop"]):
                    yuv = np.concatenate(
                        [
                            cv2.resize(yuv[:720], (640, 360)),
                            *[
                                cv2.resize(p.reshape(360, 640), (320, 180)).reshape(90, 640)
                                for p in (yuv[720:900], yuv[900:])
                            ],
                        ]
                    )
                img = cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR_I420)
                place(area, img, layer["fit"], opacity, layer["crop"])
            else:
                area[:] = 0
            label = (
                data["names"].get(key, "")
                if raw and layer["label"]
                else "Wachtbeeld"
                if not raw and not slate
                else ""
            )
            if label:
                height = max(1, round(30 * self.scale))
                strip = area[:height]
                cv2.convertScaleAbs(strip, dst=strip, alpha=0.45)
                place(
                    strip[:, area.shape[1] // 6 : area.shape[1] * 5 // 6],
                    glyphs(label, max(9, round(22 * self.scale)), "Sans", "#ffffff"),
                    opacity=opacity,
                )
            return
        if kind in ("slides", "image", "video"):
            if kind == "slides":
                key = layer["slides"][int(elapsed / layer["interval"]) % len(layer["slides"])]
            img = (
                self.movie(key, elapsed, layer["loop"]) if kind == "video" else picture(self.root / (key + ".png"))
            )
            place(area, img, layer["fit"], opacity, layer["crop"])
            return
        text = caption(layer, elapsed, data).replace("\n", " ")
        base = area.copy() if opacity < 1 else area
        if not layer["transparent"]:
            base[:] = color(layer["background"])
        if text:
            ink = glyphs(text, max(5, round(layer["size"] * self.scale)), layer["font"], layer["color"])
            h, w = ink.shape[:2]
            if h > base.shape[0] or kind != "ticker" and w > base.shape[1]:
                scale = min(base.shape[0] / h, base.shape[1] / w if kind != "ticker" else 1)
                w, h = max(1, int(w * scale)), max(1, int(h * scale))
                ink = cv2.resize(ink, (w, h))
            x = (
                (base.shape[1] - w) // 2
                if kind != "ticker"
                else base.shape[1] - int((base.shape[1] + w) * (elapsed % layer["interval"]) / layer["interval"])
            )
            y = (base.shape[0] - h) // 2
            l, r = max(0, x), min(base.shape[1], x + w)
            if r > l:
                blend(base[y : y + h, l:r], ink[:, l - x : r - x])
        if opacity < 1:
            blend(area, base, opacity)

    def draw_alert(self, canvas, alert, now):
        style = alert["style"]
        elapsed = now - alert["start"]
        progress = max(0, min(1, elapsed * 3, (style["seconds"] - elapsed) * 3))
        area = rect(canvas, style)
        if not area.size:
            return
        popup = np.empty_like(area)
        popup[:] = color(style["background"])
        margin = min(popup.shape[:2]) // 10
        start = margin
        if style["image"]:
            size = min(popup.shape[0], popup.shape[1] // 3)
            place(popup[:, :size], picture(self.root / (style["image"] + ".png")))
            start += size
        place(
            popup[margin : popup.shape[0] - margin, start : popup.shape[1] - margin],
            glyphs(alert["text"], max(9, round(52 * self.scale)), "Sans", style["color"]),
        )
        if style["animation"] == "slide":
            n = int(area.shape[1] * progress)
            if n:
                area[:, :n] = popup[:, -n:]
        else:
            blend(area, popup, progress if style["animation"] == "fade" else 1)

    def render(self, draft=None, overlays=None, test=None, elapsed=0, weather=None):
        c = self.control
        live = draft is None
        now = time.monotonic()
        canvas = np.zeros((self.height, self.width, 3), np.uint8)
        with c.lock:
            data = c.data
            p = data["program"]
            epoch = c.privacy
            if live and p["safe"]:
                self.before = self.last = None
                return canvas
            doc = copy.deepcopy(c.document()) if live else draft
            layers = doc["layers"] + (data["overlays"] if overlays is None else overlays)
            context = dict(
                names={k: v["name"] for k, v in data["cameras"].items()},
                latest=dict(data["latest"]),
                totals=dict(data["totals"]),
                weather=data.get("weather", "—") if weather is None else weather,
                border_color=doc["border_color"],
            )
            alert = c.alerts.active(p) if live else test
            take = p.get("take_id")
            frames = {}
            for key, cam in getattr(self.engine, "cameras", {}).copy().items():
                if c.available(key) and now - cam["last"] <= 2:
                    frames[key] = cam["frame"]
            slates = c.store.slate_frames()
        if live:
            if take != self.take:
                self.before = self.last
                self.take = take
                self.started = now
            if epoch != self.privacy:
                self.before = None
                self.privacy = epoch
            elapsed = now - self.started
        used = {layer["source"] for layer in layers if layer["kind"] == "video" and layer["visible"]}
        for key in self.movies.keys() - used:
            self.movies.pop(key)[0].release()
        for layer in layers:
            self.draw(canvas, layer, elapsed, context, frames, slates, round(doc["border_width"] * self.scale))
        if live:
            tr = doc["transition"]
            t = elapsed * 1000 / tr["ms"]
            if t >= 1 or tr["effect"] == "cut":
                self.before = None
            if self.before is not None:
                canvas = transition(self.before, canvas, tr["effect"], t)
            self.last = canvas
        if alert:
            canvas = canvas.copy()
            self.draw_alert(canvas, alert, now)
        if epoch != c.privacy:
            self.before = self.last = None
            canvas.fill(0)
        return canvas
