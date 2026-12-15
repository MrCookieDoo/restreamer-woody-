"""Validated public interfaces. Source URLs never cross the Studio API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Alias = str


class CameraSettings(Model):
    channel_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    alias: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    chat_enabled: bool = False


class SlateUpload(Model):
    image_data: str = Field(min_length=1, max_length=5_600_000)


class CameraPatch(Model):
    alias: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{0,31}$")
    chat_enabled: bool | None = None


class Layer(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    kind: Literal[
        "camera",
        "image",
        "video",
        "audio",
        "slides",
        "color",
        "text",
        "clock",
        "countdown",
        "ticker",
        "goal",
        "latest",
        "weather",
    ]
    name: str = Field(default="", max_length=80)
    source: str = Field(default="", max_length=80)
    slides: list[str] = Field(default_factory=list, max_length=40)
    interval: int = Field(default=5, ge=1, le=86400)
    x: float = Field(default=0, ge=0, le=1)
    y: float = Field(default=0, ge=0, le=1)
    w: float = Field(default=1, ge=0.005, le=1)
    h: float = Field(default=1, ge=0.005, le=1)
    crop: tuple[float, float, float, float] = (0, 0, 0, 0)
    opacity: float = Field(default=1, ge=0, le=1)
    visible: bool = True
    locked: bool = False
    group: str = Field(default="", max_length=40)
    fit: Literal["contain", "cover", "stretch"] = "contain"
    color: str = Field(default="#ffffff", pattern="^#[0-9a-fA-F]{6}$")
    background: str = Field(default="#151b22", pattern="^#[0-9a-fA-F]{6}$")
    transparent: bool = True
    font: Literal["Sans", "Serif", "SansMono"] = "Sans"
    size: int = Field(default=44, ge=8, le=240)
    text: str = Field(default="", max_length=500)
    animation: Literal["none", "fade", "slide"] = "none"
    label: bool = False
    loop: bool = True
    target: int = Field(default=100, ge=1, le=1000000000)
    start: int = Field(default=0, ge=0, le=1000000000)
    category: Literal["follow", "subscribe"] = "follow"


class Track(Model):
    source: str = Field(max_length=80)
    gain: float = Field(default=1, ge=0, le=2)
    mute: bool = False
    delay: int = Field(default=0, ge=0, le=2000)
    duck: bool = False


class Transition(Model):
    effect: Literal["cut", "fade", "black", "horizontal", "vertical"] = "fade"
    ms: int = Field(default=500, ge=50, le=3000)


class Composition(Model):
    layers: list[Layer] = Field(default_factory=list, max_length=36)
    tracks: list[Track] = Field(default_factory=lambda: [Track(source="main")], max_length=20)
    transition: Transition = Field(default_factory=Transition)
    border_color: str = Field(default="#85532d", pattern="^#[0-9a-fA-F]{6}$")
    border_width: int = Field(default=0, ge=0, le=12)
    main: str = Field(default="", max_length=64)
    alerts: bool = True
    rotate: bool = False


class Scene(Model):
    alias: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    name: str = Field(min_length=1, max_length=80)
    composition: Composition | None = None
    rename_from: str | None = None
    layout: Literal["six", "full", "safe"] = "six"
    cameras: list[str | None] = Field(default_factory=list, max_length=6)
    chat_enabled: bool = False


class Rotation(Model):
    enabled: bool = True
    interval_seconds: int = Field(default=180, ge=10, le=86400)
    order: list[str] = Field(default_factory=list, max_length=13)


class ProgramPatch(Model):
    safe: bool | None = None
    pinned: bool | None = None
    layout: Literal["six", "full"] | None = None
    border_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    border_width: int | None = Field(default=None, ge=0, le=12)


class Switch(Model):
    camera: str


class Hidden(Model):
    hidden: bool


class ChatSettings(Model):
    enabled: bool = False
    dry_run: bool = True
    viewer_enabled: Literal[False] = False
    global_cooldown: int = Field(default=10, ge=1, le=3600)
    user_cooldown: int = Field(default=30, ge=1, le=3600)
    twitch_channel: str = Field(default="", pattern=r"^[a-z0-9_]{0,25}$")
    youtube_channel: str = Field(default="", max_length=80)
    youtube_broadcast: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{0,80}$")


class ChatCommand(Model):
    platform: Literal["twitch", "youtube", "simulator"]
    message_id: str = Field(min_length=1, max_length=200)
    user_id: str = Field(min_length=1, max_length=200)
    role: Literal["viewer", "moderator", "owner"]
    text: str = Field(min_length=1, max_length=200)
    timestamp: float = Field(allow_inf_nan=False)
    simulate: bool = False


class BotStatus(Model):
    platform: Literal["twitch", "youtube"]
    state: Literal["disabled", "waiting", "connected", "error"]
    detail: str = Field(default="", max_length=120)
