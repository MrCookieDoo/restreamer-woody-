"""Scene documents, asset references and the short-lived alert queue."""

import re
import time
from collections import deque
from typing import Literal

from pydantic import Field

from .models import Composition, Layer, Model


class Rejected(ValueError):
    pass


def legacy(slots, layout, program):
    rectangles = [(1, 0, 2, 2), (0, 0, 1, 1), (0, 1, 1, 1), (0, 2, 1, 1), (1, 2, 1, 1), (2, 2, 1, 1)]
    if layout == "full":
        rectangles = [(0, 0, 3, 3)]
    layers = [
        Layer(
            id=f"slot{i}",
            kind="camera",
            source=(slots[i] if i < len(slots) else "") or "",
            x=x / 3,
            y=y / 3,
            w=w / 3,
            h=h / 3,
            label=True,
        )
        for i, (x, y, w, h) in enumerate(rectangles)
    ]
    return Composition(
        layers=layers,
        main="slot0",
        rotate=True,
        border_width=program["border_width"],
        border_color=program["border_color"],
    ).model_dump()


def cameras(doc):
    return sorted([l for l in doc["layers"] if l["kind"] == "camera"], key=lambda l: l["id"] != doc["main"])


def slots(doc):
    return [l["source"] or None for l in cameras(doc)]


def validate(doc, data, global_only=False):
    cams = cameras(doc)
    ids = [l["id"] for l in doc["layers"]]
    if len(set(ids)) != len(ids) or len(cams) > 6:
        raise Rejected("Gebruik unieke lagen en maximaal zes camera’s")
    assigned = [l["source"] for l in cams if l["source"]]
    if len(set(assigned)) != len(assigned):
        raise Rejected("Gebruik elke camera maximaal één keer in deze scène")
    if doc["main"] and doc["main"] not in [l["id"] for l in cams]:
        raise Rejected("Kies een bestaande hoofdlaag")
    assets = data["assets"]
    for layer in doc["layers"]:
        kind, src = layer["kind"], layer["source"]
        if kind == "clock" and "%" in re.sub(r"%[HIMSpdmyYaAbB%]", "", layer["text"]):
            raise Rejected("Gebruik bijvoorbeeld %d-%m-%Y %H:%M:%S voor de klok")
        if global_only and kind in ("camera", "audio", "video"):
            raise Rejected("Gebruik alleen grafische overlays op alle scènes")
        if kind == "camera" and src and src not in data["cameras"]:
            raise Rejected("De camera bestaat niet meer")
        if kind in ("image", "video", "audio") and assets.get(src, {}).get("kind") != kind:
            raise Rejected("Kies een passend bestand uit de mediabibliotheek")
        if kind == "slides" and (
            not layer["slides"] or any(assets.get(i, {}).get("kind") != "image" for i in layer["slides"])
        ):
            raise Rejected("Kies afbeeldingen voor de diavoorstelling")
        a, b, c, d = layer["crop"]
        if not (
            min(a, b, c, d) >= 0
            and a + c < 0.99
            and b + d < 0.99
            and layer["x"] + layer["w"] <= 1.00001
            and layer["y"] + layer["h"] <= 1.00001
        ):
            raise Rejected("Controleer de positie en uitsnede van de laag")
    sources = [t["source"] for t in doc["tracks"]]
    if len(set(sources)) != len(sources) or any(
        s != "main" and s not in data["cameras"] and assets.get(s, {}).get("kind") not in ("audio", "video")
        for s in sources
    ):
        raise Rejected("Ongeldige of dubbele audiobron")
    return doc


EventKind = Literal["follow", "subscribe", "gift", "raid", "bits", "superchat", "sticker", "milestone", "manual"]


class AlertStyle(Model):
    enabled: bool = True
    text: str = Field(default="Bedankt, {naam}!", max_length=200)
    image: str = ""
    sound: str = ""
    volume: float = Field(default=0.6, ge=0, le=1)
    seconds: int = Field(default=6, ge=1, le=60)
    x: float = Field(default=0.25, ge=0, le=0.95)
    y: float = Field(default=0.08, ge=0, le=0.95)
    w: float = Field(default=0.5, ge=0.05, le=1)
    h: float = Field(default=0.16, ge=0.05, le=1)
    color: str = Field(default="#ffffff", pattern="^#[0-9a-fA-F]{6}$")
    background: str = Field(default="#193349", pattern="^#[0-9a-fA-F]{6}$")
    animation: Literal["fade", "slide", "none"] = "fade"


class AlertConfig(Model):
    enabled: bool = False
    styles: dict[EventKind, AlertStyle] = Field(default_factory=dict)


class Event(Model):
    platform: Literal["twitch", "youtube", "local"]
    kind: EventKind
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(default="", max_length=100)
    amount: str = Field(default="", max_length=50)
    count: int = Field(default=1, ge=0, le=1000000000)
    timestamp: float = Field(allow_inf_nan=False)
    broadcast: str = Field(default="", max_length=80)


def alert_style(config, kind):
    return config["styles"].get(kind) or AlertStyle().model_dump()


def format_alert(event, style):
    result = style["text"]
    for tag, value in [("bedrag", event["amount"]), ("aantal", event["count"]), ("naam", event["name"])]:
        result = result.replace("{" + tag + "}", str(value))
    return result[:300]


class Alerts:
    def __init__(self):
        self.queue = deque(maxlen=50)
        self.paused = False
        self.current = None

    def clear(self):
        self.queue.clear()
        self.current = None

    def enqueue(self, controller, event, local=False):
        data = controller.data
        cfg = data["alerts"]
        if not local:
            if event.platform == "local" or event.kind == "manual":
                raise Rejected("Alleen de beheerder kan handmatig melden")
            if not cfg["enabled"]:
                return False
            if (
                event.platform == "youtube"
                and event.kind != "follow"
                and (not event.broadcast or event.broadcast != data["chat"].get("youtube_broadcast"))
            ):
                return False
            if abs(controller.clock() - event.timestamp) > 180 or not controller.store.claim_message(
                "alert:" + event.platform, event.id, controller.clock()
            ):
                return False
            if event.kind in ("follow", "subscribe"):
                data["latest"][event.kind] = event.name
                data["totals"][event.kind] = data["totals"].get(event.kind, 0) + 1
                controller.changed()
        if data["program"]["safe"] or not data["program"].get("composition", {}).get("alerts", True):
            return False
        style = alert_style(cfg, event.kind)
        if not style["enabled"] or len(self.queue) == self.queue.maxlen:
            return False
        self.queue.append((event.model_dump(), style))
        return True

    def active(self, program):
        if program["safe"] or not program.get("composition", {}).get("alerts", True):
            self.clear()
            return None
        now = time.monotonic()
        if self.current and now - self.current["start"] >= self.current["style"]["seconds"]:
            self.current = None
        if not self.current and not self.paused and self.queue:
            event, style = self.queue.popleft()
            self.current = {"text": format_alert(event, style), "style": style, "start": now}
        return self.current
