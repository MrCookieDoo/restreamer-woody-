import base64
import io
import subprocess
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from woody.controller import Controller
from woody.media import Upload, import_file
from woody.mixer import Mixer
from woody.models import Composition, Layer, Scene, Track
from woody.render import Renderer
from woody.studio import Event, Rejected, validate


def test_preview_isolated_and_live_restart(control):
    doc = Composition(layers=[Layer(kind="color", id="bg", color="#123456")]).model_dump()
    before = control.state()["program"]
    r = Renderer(control, None, 640)
    assert list(r.render(doc)[50, 50]) == [86, 52, 18]
    control.save_scene(Scene(name="Blauw", alias="blue", composition=doc).model_dump())
    assert before == control.state()["program"]
    control.apply_scene("blue")
    doc["layers"][0]["color"] = "#000000"
    control.save_scene(Scene(name="Zwart", alias="black", rename_from="blue", composition=doc).model_dump())
    assert "blue" not in control.data["scenes"]
    assert list(r.render()[50, 50]) == [86, 52, 18]
    saved = Controller(control.store)
    assert saved.document() == control.document()


def test_mask_preempts_transition_and_audio_delay(control):
    cid = next(iter(control.data["cameras"]))
    doc = Composition(
        layers=[Layer(id="a", kind="camera", source=cid)], main="a", tracks=[Track(source="main", delay=40)]
    ).model_dump()
    control.take(doc)
    video = bytes([235]) * (1280 * 720) + bytes([128]) * (640 * 720)
    e = SimpleNamespace(
        cameras={cid: dict(frame=video, last=time.monotonic())},
        epoch=0,
        silence=bytes(3840),
        _take_audio=lambda k: bytes([50]) * 3840,
    )
    r = e.renderer = Renderer(control, e, 640)
    m = Mixer(control)
    assert r.render()[40, 40, 0] > 250
    assert not any(m.block(e, 0))
    assert not any(m.block(e, 1))
    assert any(m.block(e, 2))
    control.take(Composition().model_dump())
    assert r.render()[40, 40, 0] > 240
    control.hide(cid, True)
    assert not r.render().any()
    control.take(doc)
    assert not any(m.block(e, 3))
    control.hide(cid, False)
    assert not any(m.block(e, 4))
    control.set_program({"safe": True})
    assert not r.render().any()


def test_overlay_order_visibility_and_validation(control):
    layers = [
        Layer(id="a", kind="color", color="#ff0000"),
        Layer(id="b", kind="color", color="#0000ff", w=0.5, opacity=0.5),
    ]
    doc = Composition(layers=layers).model_dump()
    r = Renderer(control, None, 640)
    frame = r.render(doc)
    assert list(frame[0, 0]) == [128, 0, 128]
    assert list(frame[0, 600]) == [0, 0, 255]
    doc["layers"][1]["visible"] = False
    assert list(r.render(doc)[0, 0]) == [0, 0, 255]
    doc["layers"][1]["crop"] = [1, 0, 0, 0]
    with pytest.raises(Rejected):
        validate(doc, control.data)
    with pytest.raises(Rejected):
        validate(Composition(layers=[Layer(id="a", kind="image", source="../foo")]).model_dump(), control.data)
    with pytest.raises(Rejected):
        validate(Composition(layers=[Layer(id=str(i), kind="camera") for i in range(7)]).model_dump(), control.data)


def test_alert_dedup_selection_and_privacy(control):
    control.data["chat"]["youtube_broadcast"] = "main"
    control.data["alerts"]["enabled"] = True
    event = Event(
        platform="youtube", id="abc", name="Test", kind="superchat", timestamp=control.clock(), broadcast="wrong"
    )
    assert not control.alerts.enqueue(control, event)
    event.broadcast = "main"
    assert control.alerts.enqueue(control, event)
    assert not control.alerts.enqueue(control, event)
    assert "Test" in control.state()["alert_queue"]["current"]
    control.set_program({"safe": True})
    assert not control.state()["alert_queue"]["current"]
    assert not control.alerts.queue


def test_image_and_sound(control, tmp_path):
    image = io.BytesIO()
    Image.new("RGBA", (128, 72), (255, 255, 255, 128)).save(image, format="PNG")
    path = control.store.media
    key, meta = import_file(path, Upload(name="im.png", data=base64.b64encode(image.getvalue()).decode()))
    control.data["assets"][key] = meta
    doc = Composition(layers=[Layer(id="im", kind="image", source=key)]).model_dump()
    assert Renderer(control, None, 640).render(doc)[20, 20, 0] == 128
    with pytest.raises(Rejected):
        import_file(path, Upload(name="bad.mp4", data=base64.b64encode(b"#EXTM3U").decode()))
    video = tmp_path / "v.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:size=320x180",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
    )
    key, meta = import_file(path, Upload(name="v.mp4", data=base64.b64encode(video.read_bytes()).decode()))
    control.data["assets"][key] = meta
    control.take(
        Composition(
            layers=[Layer(id="v", kind="video", source=key, loop=False)], tracks=[Track(source=key)]
        ).model_dump()
    )
    r = Renderer(control, None, 640)
    assert r.render()[90, 100, 2] > 220
    assert not r.render(control.document(), elapsed=2).any()
    engine = SimpleNamespace(renderer=r, epoch=0, silence=bytes(3840))
    m = Mixer(control)
    m.block(engine, 0)
    assert np.frombuffer(m.block(engine, 5), dtype="<i2").max() > 100
    control.set_program({"safe": True})
    assert not any(m.block(engine, 6))


def test_version_one_backup_and_legacy_full_scene(tmp_path):
    import sqlite3

    from cryptography.fernet import Fernet
    from woody.storage import Store

    path = tmp_path / "old.sqlite"
    secret = Fernet.generate_key().decode()
    db = Store(str(path), secret)
    cfg = Controller(db).data
    cfg["scenes"]["old"] = {"layout": "full", "alias": "old", "name": "Old", "chat_enabled": False, "cameras": []}
    cfg.pop("assets")
    db.save(cfg)
    db.db.execute("PRAGMA user_version=1")
    db.close()
    migrated = Store(str(path), secret)
    controller = Controller(migrated)
    controller.apply_scene("old")
    assert len(controller.document()["layers"]) == 1
    assert controller.document()["layers"][0]["w"] == 1
    migrated.close()
    backup = sqlite3.connect(str(path) + ".v1.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "composition" not in backup.execute("SELECT data FROM config").fetchone()[0]
    backup.close()


def test_simulated_chat_does_not_clear_alerts(control):
    from woody.models import ChatCommand

    control.save_scene(
        Scene(name="Stil", alias="stil", chat_enabled=True, composition=Composition(alerts=False)).model_dump()
    )
    control.alerts.enqueue(
        control, Event(platform="local", kind="manual", id="m", timestamp=control.clock()), local=True
    )
    command = ChatCommand(
        platform="simulator",
        message_id="t",
        user_id="test",
        role="owner",
        text="!scene stil",
        timestamp=control.clock(),
    )
    assert control.chat(command, preview=True)["accepted"]
    assert control.state()["alert_queue"]["current"]
