"""Operations for local drafts, the media library and the alert queue."""

import base64
import json
import threading
import time

import cv2
from fastapi import APIRouter, Depends
from pydantic import Field

from .media import Upload, import_file
from .models import Composition, Layer, Model, Track
from .render import Renderer
from .studio import AlertConfig, AlertStyle, Event, Rejected, validate


class Preview(Model):
    composition: Composition
    overlays: list[Layer] | None = Field(default=None, max_length=16)
    elapsed: float = Field(default=0, ge=0, le=1e8)
    weather: str = Field(default="", max_length=100)
    test: AlertStyle | None = None
    alert_age: float = Field(default=0, ge=0, le=60)


class Graphics(Model):
    overlays: list[Layer] = Field(max_length=16)
    weather: str = Field(default="", max_length=100)


class LiveMix(Model):
    tracks: list[Track] = Field(max_length=20)
    take_id: int


def check_style(style, data):
    if style.x + style.w > 1.00001 or style.y + style.h > 1.00001:
        raise Rejected("Plaats de melding binnen het beeld")
    for key, kind in [(style.image, "image"), (style.sound, "audio")]:
        if key and data["assets"].get(key, {}).get("kind") != kind:
            raise Rejected("Controleer de afbeelding en het geluid van de melding")


def install(app, prefix, c, engine, admin, bot, state):
    router = APIRouter(prefix=prefix, dependencies=[Depends(admin)])
    preview = Renderer(c, engine, 640)
    preview_lock = threading.Lock()
    upload_lock = threading.Lock()

    @router.post("/scenes/validate")
    def validate_scene(body: Composition):
        with c.lock:
            return {"composition": validate(body.model_dump(), c.data)}

    @router.post("/program/take")
    def take(body: Composition):
        c.take(body.model_dump())
        return state()

    @router.put("/program/mix")
    def mix(body: LiveMix):
        with c.lock:
            p = c.data["program"]
            if p.get("take_id") != body.take_id or "composition" not in p:
                raise Rejected("Het programma is inmiddels veranderd")
            doc = dict(p["composition"], tracks=body.model_dump()["tracks"])
            p["composition"] = validate(doc, c.data)
            c.privacy += 1
            c.changed()
        return state()

    @router.post("/preview")
    def render(body: Preview):
        with preview_lock:
            with c.lock:
                draft = validate(body.composition.model_dump(), c.data)
                overlays = None
                if body.overlays is not None:
                    overlays = validate(Composition(layers=body.overlays).model_dump(), c.data, True)["layers"]
                test = None
                if body.test:
                    check_style(body.test, c.data)
                    text = (
                        body.test.text.replace("{naam}", "Woody")
                        .replace("{bedrag}", "€ 5")
                        .replace("{aantal}", "3")
                    )
                    test = dict(text=text, style=body.test.model_dump(), start=time.monotonic() - body.alert_age)
            canvas = preview.render(draft, overlays, test, body.elapsed, body.weather)
            ok, frame = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if not ok:
                raise Rejected("Voorbeeld niet beschikbaar")
            return {"image": "data:image/jpeg;base64," + base64.b64encode(frame).decode()}

    @router.post("/assets")
    def upload(body: Upload):
        with upload_lock:
            key, meta = import_file(c.store.media, body)
            with c.lock:
                c.data["assets"][key] = meta
                c.changed()
        return dict(state(), asset_id=key)

    @router.delete("/assets/{key}")
    def remove_asset(key: str):
        with upload_lock, c.lock:
            if key not in c.data["assets"]:
                raise Rejected("Bestand ontbreekt")
            if key in json.dumps([c.data[k] for k in ("program", "scenes", "overlays", "alerts")]):
                raise Rejected("Dit bestand is nog in gebruik")
            del c.data["assets"][key]
            c.changed()
            for suffix in (".png", ".mp4", ".pcm"):
                (c.store.media / (key + suffix)).unlink(missing_ok=True)
        return state()

    @router.put("/overlays")
    def graphics(body: Graphics):
        with c.lock:
            c.data["overlays"] = validate(Composition(layers=body.overlays).model_dump(), c.data, True)["layers"]
            c.data["weather"] = body.weather
            c.changed()
        return state()

    @router.put("/alerts")
    def alerts(body: AlertConfig):
        with c.lock:
            for style in body.styles.values():
                check_style(style, c.data)
            c.data["alerts"] = body.model_dump()
            if not body.enabled:
                c.alerts.clear()
            c.changed()
        return state()

    @router.post("/alerts/manual")
    def manual(body: Event):
        with c.lock:
            if not c.alerts.enqueue(c, body, local=True):
                raise Rejected("De melding is geblokkeerd of de wachtrij is vol")
        return state()

    @router.post("/alerts/{action}")
    def control(action: str):
        with c.lock:
            if action == "clear":
                c.alerts.clear()
            elif action == "skip":
                c.alerts.current = None
            elif action in ("pause", "resume"):
                c.alerts.paused = action == "pause"
            else:
                raise Rejected("Onbekende actie")
        return state()

    @app.post(prefix + "/bot/event", dependencies=[Depends(bot)])
    def event(body: Event):
        with c.lock:
            return {"queued": c.alerts.enqueue(c, body)}

    app.include_router(router)
