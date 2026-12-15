"""Decode only local, normalized library assets in the live renderer."""

import base64
import hashlib
import io
import json
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from pydantic import Field

from .models import Model
from .studio import Rejected


class Upload(Model):
    name: str = Field(min_length=1, max_length=120)
    data: str = Field(max_length=44739244)


def import_file(directory, upload):
    try:
        raw = base64.b64decode(upload.data, validate=True)
        if not raw or len(raw) > 32 * 1024**2:
            raise ValueError()
        key = hashlib.sha256(raw).hexdigest()
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            root = Path(tmp)
            suffix = Path(upload.name).suffix.lower()
            if suffix in (".png", ".jpg", ".jpeg", ".webp"):
                with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as img:
                    if img.width * img.height > 16000000:
                        raise ValueError()
                    img.thumbnail((1920, 1080))
                    ImageOps.exif_transpose(img).convert("RGBA").save(root / (key + ".png"))
                meta = {"kind": "image", "audio": False}
            else:
                meta = transcode(root, key, suffix, raw)
            for path in root.glob(key + ".*"):
                path.replace(directory / path.name)
            return key, dict(meta, name=upload.name)
    except (ValueError, KeyError, OSError, Image.DecompressionBombError, subprocess.SubprocessError) as error:
        raise Rejected(
            "Ongeldig bestand. Gebruik PNG, JPEG, WebP, MP4, WebM, MP3, WAV of AAC tot 32 MB en 5 minuten."
        ) from error


def transcode(root, key, suffix, raw):
    container = {".mp4": "mov", ".webm": "matroska", ".mp3": "mp3", ".aac": "aac", ".wav": "wav"}[suffix]
    path = root / "input"
    path.write_bytes(raw)
    args = ["-v", "error", "-protocol_whitelist", "file", "-f", container, "-i", str(path)]
    probe = subprocess.run(
        ["ffprobe", *args, "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json"],
        capture_output=True,
        check=True,
        timeout=10,
    )
    info = json.loads(probe.stdout)
    duration = float(info["format"]["duration"])
    if not 0 < duration <= 300:
        raise ValueError()
    video = suffix in (".mp4", ".webm")
    audio = any(s["codec_type"] == "audio" for s in info["streams"])
    if any(s.get("width", 0) * s.get("height", 0) > 8294400 for s in info["streams"]) or not (video or audio):
        raise ValueError()
    cmd = ["ffmpeg", "-nostdin", "-threads", "2", "-filter_threads", "1", *args]
    if video:
        cmd += [
            "-map",
            "0:v:0",
            "-t",
            "300",
            "-vf",
            "fps=25,scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-g",
            "25",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            "2500k",
            str(root / (key + ".mp4")),
        ]
    if audio:
        cmd += ["-map", "0:a:0", "-t", "300", "-ar", "48000", "-ac", "2", "-f", "s16le", str(root / (key + ".pcm"))]
    subprocess.run(cmd, check=True, capture_output=True, timeout=100)
    return {"kind": "video" if video else "audio", "audio": audio, "duration": duration}


@lru_cache(maxsize=10)
def samples(path):
    return np.memmap(path, dtype="<i2", mode="r").reshape(-1, 2)


def read_audio(directory, key, seconds, loop):
    block = np.zeros((960, 2), dtype=np.float32)
    try:
        pcm = samples(directory / (key + ".pcm"))
    except (OSError, ValueError):
        return block
    start = max(0, round(seconds * 48000))
    if loop:
        return np.take(pcm, np.arange(start, start + 960), axis=0, mode="wrap").astype(np.float32)
    if start < len(pcm):
        part = pcm[start : start + 960]
        block[: len(part)] = part
    return block
