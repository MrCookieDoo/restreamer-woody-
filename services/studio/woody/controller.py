"""One authority for UI, scheduler and bot, including permanent privacy masks."""

import copy
import threading
import time

from .models import ChatSettings, Composition, Rotation
from .studio import AlertConfig, Alerts, Rejected, cameras, legacy, slots, validate


class Controller:
    def __init__(self, store, clock=time.time):
        self.store, self.clock = store, clock
        self.lock = threading.RLock()
        self.data = store.load() or {
            "cameras": {},
            "scenes": {},
            "rotation": Rotation().model_dump(),
            "program": {
                "safe": True,
                "pinned": False,
                "layout": "six",
                "slots": [],
                "border_color": "#85532d",
                "border_width": 4,
            },
            "chat": ChatSettings().model_dump(),
        }
        blocked = self.data.setdefault("blocked_camera_ids", [])
        for cid, camera in self.data["cameras"].items():
            if camera["hidden"] and cid not in blocked:
                blocked.append(cid)
        self.alerts = Alerts()
        self.data.setdefault("assets", {})
        self.data.setdefault("overlays", [])
        self.data.setdefault("alerts", AlertConfig().model_dump())
        self.data.setdefault("latest", {})
        self.data.setdefault("totals", {})
        self.data["chat"].setdefault("youtube_broadcast", "")
        for scene in self.data["scenes"].values():
            if not scene.get("composition") and scene["layout"] != "safe":
                scene["composition"] = legacy(scene["cameras"], scene["layout"], self.data["program"])
        for item in [self.data["program"], *self.data["scenes"].values()]:
            if item.get("composition"):
                item["composition"] = Composition.model_validate(item["composition"]).model_dump()
        self.store.save(self.data)
        self.health = {}
        self.bots = {}
        self.global_last = 0.0
        self.user_last = {}
        self.next_switch = clock() + self.data["rotation"]["interval_seconds"]
        self.revision = 0
        self.privacy = 0
        self.instance = str(time.time_ns())

    def changed(self):
        self.store.save(self.data)
        self.revision += 1

    def available(self, camera):
        c = self.data["cameras"].get(camera)
        return bool(c and not c["hidden"] and self.health.get(camera, {}).get("state") == "online")

    def state(self):
        with self.lock:
            data = copy.deepcopy(self.data)
            for cid, camera in data["cameras"].items():
                camera.pop("source", None)
                slate = self.store.slate(cid)
                camera["slate_version"] = slate["version"] if slate else None
                camera.update(self.health.get(cid, {"state": "connecting", "audio": False}))
            data["program"]["audio_camera"] = self.audio_camera()
            data["program"]["next_switch_in"] = max(0, round(self.next_switch - self.clock()))
            data["bots"] = copy.deepcopy(self.bots)
            active = self.alerts.active(self.data["program"])
            data["alert_queue"] = {
                "count": len(self.alerts.queue),
                "paused": self.alerts.paused,
                "current": active["text"] if active else "",
            }
            data["instance"] = self.instance
            data["revision"] = self.revision
            return data

    def sources(self):
        with self.lock:
            return {cid: self.store.decrypt(c["source"]) for cid, c in self.data["cameras"].items()}

    def add_camera(self, settings, name, source):
        with self.lock:
            cid = settings["channel_id"]
            if cid not in self.data["cameras"] and len(self.data["cameras"]) >= 13:
                raise Rejected("Maximaal 13 camera’s")
            self.unique_alias(settings["alias"], cid)
            previous = self.data["cameras"].get(cid, {})
            self.data["cameras"][cid] = {
                **settings,
                "name": name[:80],
                "source": self.store.encrypt(source),
                "hidden": previous.get("hidden", False) or cid in self.data["blocked_camera_ids"],
            }
            if cid not in self.data["rotation"]["order"]:
                self.data["rotation"]["order"].append(cid)
            self.changed()

    def unique_alias(self, alias, cid):
        if any(k != cid and c["alias"] == alias for k, c in self.data["cameras"].items()):
            raise Rejected("Deze camera-alias bestaat al")

    def patch_camera(self, cid, patch):
        with self.lock:
            camera = self.camera(cid)
            if "alias" in patch:
                self.unique_alias(patch["alias"], cid)
            camera.update(patch)
            self.changed()

    def camera(self, cid):
        if cid not in self.data["cameras"]:
            raise Rejected("Onbekende camera")
        return self.data["cameras"][cid]

    def remove_camera(self, cid):
        with self.lock:
            self.camera(cid)
            self.store.delete_slate(cid)
            self.privacy += 1
            del self.data["cameras"][cid]
            self.health.pop(cid, None)
            for item in [self.data["program"], *self.data["scenes"].values()]:
                doc = item.get("composition")
                if doc:
                    for layer in cameras(doc):
                        if layer["source"] == cid:
                            layer["source"] = ""
                    doc["tracks"] = [t for t in doc["tracks"] if t["source"] != cid]
            self.data["rotation"]["order"] = [c for c in self.data["rotation"]["order"] if c != cid]
            self.data["program"]["slots"] = [None if c == cid else c for c in self.data["program"]["slots"]]
            for scene in self.data["scenes"].values():
                scene["cameras"] = [None if c == cid else c for c in scene["cameras"]]
            self.changed()

    def set_slate(self, cid, slate):
        with self.lock:
            self.camera(cid)
            if slate is None:
                self.store.delete_slate(cid)
            else:
                self.store.put_slate(cid, slate)
            self.changed()

    def hide(self, cid, hidden):
        with self.lock:
            self.privacy += 1
            self.camera(cid)["hidden"] = hidden
            blocked = self.data["blocked_camera_ids"]
            if hidden and cid not in blocked:
                blocked.append(cid)
            elif not hidden and cid in blocked:
                blocked.remove(cid)
            # Keep the slot assignment; the render mask is enforced on every frame.
            self.changed()

    def set_health(self, cid, state, audio=False, reason=""):
        with self.lock:
            status = {"state": state, "audio": audio}
            if reason:
                status["reason"] = reason
            if self.health.get(cid) != status:
                if state != "online":
                    self.privacy += 1
                self.health[cid] = status
                self.revision += 1

    def audio_camera(self):
        p = self.data["program"]
        cid = (p["slots"] or [None])[0]
        if p.get("composition"):
            layers = cameras(p["composition"])
            if (
                not layers
                or not layers[0]["visible"]
                or not layers[0]["opacity"]
                or not any(t["source"] == "main" and not t["mute"] for t in p["composition"]["tracks"])
            ):
                return None
        return cid if not p["safe"] and self.available(cid) else None

    def frame_state(self):
        with self.lock:
            p = copy.deepcopy(self.data["program"])
            assigned = p["slots"]
            p["slots"] = [cid if not p["safe"] and self.available(cid) else None for cid in assigned]
            p["slates"] = [
                cid if not p["safe"] and cid in self.data["cameras"] and not self.available(cid) else None
                for cid in assigned
            ]
            p["names"] = {cid: c["name"] for cid, c in self.data["cameras"].items()}
            return p

    def set_program(self, patch):
        with self.lock:
            p = self.data["program"]
            if "layout" in patch:
                p.pop("composition", None)
                p.pop("alias", None)
                p.pop("take_id", None)
            if "layout" in patch or "safe" in patch:
                self.privacy += 1
            if patch.get("safe"):
                self.alerts.clear()
            for k in ("border_width", "border_color"):
                if k in patch and p.get("composition"):
                    p["composition"][k] = patch[k]
            p.update(patch)
            if patch.get("safe") is False and not self.data["program"]["slots"]:
                self.fill_round()
            self.reset_timer()
            self.changed()

    def reset_timer(self):
        self.next_switch = self.clock() + self.data["rotation"]["interval_seconds"]

    def switch(self, cid, *, bot=False):
        with self.lock:
            camera = self.camera(cid)
            if not self.available(cid):
                raise Rejected("Camera is verborgen of offline")
            p = self.data["program"]
            if bot and (p["safe"] or p["pinned"]):
                raise Rejected("De regie is vergrendeld")
            if bot and not camera["chat_enabled"]:
                raise Rejected("Camera is niet beschikbaar via chat")
            slots = (p["slots"] + [None] * 6)[:6]
            if cid in slots:
                index = slots.index(cid)
                slots[0], slots[index] = slots[index], slots[0]
            else:
                slots = [cid, *slots[:5]]
            if p.get("composition"):
                panes = cameras(p["composition"])
                if not panes:
                    raise Rejected("Deze scène heeft geen cameravak")
                for pane, source in zip(panes, slots):
                    pane["source"] = source or ""
                slots = slots[: len(panes)]
            self.privacy += 1
            p.update(slots=slots, safe=False)
            self.reset_timer()
            self.changed()

    def fill_round(self, advance=False):
        p = self.data["program"]
        order = [cid for cid in self.data["rotation"]["order"] if self.available(cid)]
        if not order:
            if not p.get("composition"):
                p["slots"] = []
            return
        current = (p["slots"] or [None])[0]
        index = (order.index(current) + int(advance)) % len(order) if current in order else 0
        chosen = (order[index:] + order[:index])[:6]
        if p.get("composition"):
            panes = cameras(p["composition"])
            for pane, source in zip(panes, chosen + [None] * 6):
                pane["source"] = source or ""
            chosen = slots(p["composition"])
        p["slots"] = chosen

    def tick(self):
        with self.lock:
            p, r = self.data["program"], self.data["rotation"]
            if p.get("composition") and not p["composition"]["rotate"]:
                return
            if (
                r["enabled"]
                and not p["safe"]
                and not p["pinned"]
                and not p.get("composition")
                and len(p["slots"]) < 6
            ):
                previous = p["slots"].copy()
                self.fill_round()
                if p["slots"] != previous:
                    self.changed()
            if self.clock() >= self.next_switch:
                if r["enabled"] and not p["safe"] and not p["pinned"]:
                    self.fill_round(advance=True)
                    self.changed()
                self.reset_timer()

    def rotation(self, settings):
        with self.lock:
            order = settings["order"]
            if len(set(order)) != len(order) or any(cid not in self.data["cameras"] for cid in order):
                raise Rejected("Ongeldige camerarotatie")
            self.data["rotation"] = settings
            self.reset_timer()
            self.changed()

    def save_scene(self, scene):
        with self.lock:
            scene = copy.deepcopy(scene)
            if scene.get("composition"):
                scene["cameras"] = slots(validate(scene["composition"], self.data))
            elif scene["layout"] != "safe":
                scene["composition"] = legacy(scene["cameras"], scene["layout"], self.data["program"])
            cams = [cid for cid in scene["cameras"] if cid is not None]
            if len(set(cams)) != len(cams) or any(cid not in self.data["cameras"] for cid in cams):
                raise Rejected("Scène bevat onbekende of dubbele camera’s")
            old = scene.pop("rename_from", None)
            if old and old != scene["alias"]:
                if old not in self.data["scenes"] or scene["alias"] in self.data["scenes"]:
                    raise Rejected("De oorspronkelijke scène ontbreekt of de nieuwe alias bestaat al")
                del self.data["scenes"][old]
            self.data["scenes"][scene["alias"]] = scene
            self.changed()

    def take(self, doc, alias=""):
        with self.lock:
            validate(doc, self.data)
            if not doc["alerts"]:
                self.alerts.clear()
            self.data["program"].update(
                composition=copy.deepcopy(doc),
                alias=alias,
                safe=False,
                layout="six",
                slots=(slots(doc) + [None] * 6)[:6],
                border_color=doc["border_color"],
                border_width=doc["border_width"],
                take_id=time.monotonic_ns() // 1000,
            )
            self.reset_timer()
            self.changed()

    def document(self):
        p = self.data["program"]
        return p.get("composition") or legacy(p["slots"], p["layout"], p)

    def apply_scene(self, alias, *, bot=False):
        with self.lock:
            scene = self.data["scenes"].get(alias)
            if not scene:
                raise Rejected("Onbekende scène")
            p = self.data["program"]
            if bot:
                if p["pinned"] or p["safe"] or scene["layout"] == "safe":
                    raise Rejected("De regie is vergrendeld")
                if not scene["chat_enabled"] or any(
                    not self.camera(cid)["chat_enabled"] for cid in scene["cameras"] if cid is not None
                ):
                    raise Rejected("Scène is niet beschikbaar via chat")
            if scene["layout"] != "safe" and scene.get("composition"):
                if bot and any(
                    t["source"] in self.data["cameras"] and not self.camera(t["source"])["chat_enabled"]
                    for t in scene["composition"]["tracks"]
                ):
                    raise Rejected("Audiobron is niet beschikbaar via chat")
                return self.take(scene["composition"], alias)
            self.privacy += 1
            self.alerts.clear()
            p.pop("composition", None)
            p.update(
                safe=scene["layout"] == "safe",
                layout="full" if scene["layout"] == "full" else "six",
                slots=(scene["cameras"] + [None] * 6)[:6],
            )
            self.reset_timer()
            self.changed()

    def chat_settings(self, settings):
        with self.lock:
            self.data["chat"] = settings
            self.changed()

    def chat(self, message, *, preview=False):
        with self.lock:
            now = self.clock()
            actor = f"{message.platform}:{message.user_id}"
            command = message.text.strip().lower().split()
            action = command[0] if command else ""
            simulated = preview or message.simulate or self.data["chat"]["dry_run"]
            outcome = {"accepted": False, "simulated": simulated, "reply": ""}
            try:
                if abs(now - message.timestamp) > 30:
                    raise Rejected("Verouderd bericht")
                if not simulated and not self.store.claim_message(message.platform, message.message_id, now):
                    raise Rejected("Dubbel bericht")
                if not preview and not self.data["chat"]["enabled"]:
                    raise Rejected("Chatbediening staat uit")
                if action in ("!cameras", "!scenes") and len(command) == 1:
                    items = self.data["cameras"].values() if action == "!cameras" else self.data["scenes"].values()
                    outcome.update(
                        accepted=True,
                        reply=", ".join(
                            c["alias"] for c in items if c["chat_enabled"] and not c.get("hidden", False)
                        )
                        or "Geen beschikbaar",
                    )
                    return outcome
                if message.role not in ("moderator", "owner"):
                    raise Rejected("Alleen moderators en de kanaaleigenaar mogen wisselen")
                if len(command) != 2 or action not in ("!camera", "!scene", "!auto"):
                    raise Rejected("Gebruik !camera <alias>, !scene <alias> of !auto on/off")
                p, settings = self.data["program"], self.data["chat"]
                if p["safe"] or p["pinned"]:
                    raise Rejected("De regie is vergrendeld")
                if not simulated:
                    if (
                        now - self.global_last < settings["global_cooldown"]
                        or now - self.user_last.get(actor, 0) < settings["user_cooldown"]
                    ):
                        raise Rejected("Wacht even voor de volgende chatwissel")
                # Execute against a private copy for the simulator; no output changes or cooldowns.
                original = copy.deepcopy(self.data) if simulated else None
                original_timer, original_revision = self.next_switch, self.revision
                original_changed = self.changed
                if simulated:
                    original_alerts = self.alerts
                    self.alerts = Alerts()
                    self.changed = lambda: None
                try:
                    if action == "!camera":
                        cid = next((cid for cid, c in self.data["cameras"].items() if c["alias"] == command[1]), "")
                        self.switch(cid, bot=True)
                    elif action == "!scene":
                        self.apply_scene(command[1], bot=True)
                    else:
                        if command[1] not in ("on", "off"):
                            raise Rejected("Gebruik !auto on/off")
                        self.rotation({**self.data["rotation"], "enabled": command[1] == "on"})
                finally:
                    if simulated:
                        self.data, self.next_switch, self.revision = original, original_timer, original_revision
                        self.alerts = original_alerts
                        self.changed = original_changed
                if not simulated:
                    self.global_last = now
                    self.user_last[actor] = now
                outcome.update(accepted=True, reply="Simulatie: toegestaan" if simulated else "Uitgevoerd")
            except Rejected as error:
                outcome["reply"] = str(error)
            finally:
                self.store.audit(actor, action, outcome["reply"])
            return outcome
