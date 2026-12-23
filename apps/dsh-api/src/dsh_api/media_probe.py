"""D13 多模态元数据探测。

不依赖 ffmpeg / PIL，按魔数解析常见容器的基础属性，供附件列表与预览使用。
探测失败时退化为按 MIME / 扩展名分类，绝不阻断上传。
"""

from __future__ import annotations

import re
import struct
from pathlib import PurePosixPath
from typing import Any

_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic", ".avif"}
_AUDIO_EXT = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".amr"}
_VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
_DOC_EXT = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".odt", ".odp"}
_TEXT_EXT = {".txt", ".md", ".csv", ".log", ".rst", ".tex"}
_CODE_EXT = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".kt", ".rb",
    ".php", ".c", ".h", ".cpp", ".cs", ".swift", ".sql", ".sh", ".ps1",
    ".css", ".scss", ".html", ".vue", ".json", ".yaml", ".yml", ".toml", ".xml",
}

_MP3_BITRATES = {
    (1, 3): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    (1, 2): [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
    (1, 1): [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
}
_MP3_RATES = {1: [44100, 48000, 32000], 2: [22050, 24000, 16000], 25: [11025, 12000, 8000]}


def probe(raw: bytes, mime_type: str, filename: str) -> dict[str, Any]:
    """返回 {"media_kind": ..., "metadata": {...}}，任何解析异常都只降级不抛出。"""
    name = PurePosixPath(filename).name or "attachment"
    suffix = PurePosixPath(name).suffix.lower()
    metadata: dict[str, Any] = {}
    kind = _kind_from_mime(mime_type) or _kind_from_ext(suffix)

    try:
        magic_kind, magic_meta = _from_magic(raw)
    except Exception:  # 损坏或截断的文件不影响上传
        magic_kind, magic_meta = None, {}
    if magic_kind:
        kind = magic_kind
    metadata.update(magic_meta)

    if kind in ("TEXT", "CODE"):
        metadata.update(_text_stats(raw))
        if kind == "CODE" and suffix:
            metadata["language"] = suffix.lstrip(".")
    if kind is None:
        kind = "FILE"
    metadata.setdefault("byte_size", len(raw))
    metadata.setdefault("format", suffix.lstrip(".") or mime_type.split("/")[-1] or "unknown")
    return {"media_kind": kind, "metadata": metadata}


def classify(mime_type: str, filename: str = "") -> str:
    """仅有元信息（如预签名登记）时按 MIME / 扩展名分类。"""
    suffix = PurePosixPath(PurePosixPath(filename).name).suffix.lower() if filename else ""
    return _kind_from_mime(mime_type) or _kind_from_ext(suffix) or "FILE"


def _kind_from_mime(mime_type: str) -> str | None:
    mime = (mime_type or "").split(";")[0].strip().lower()
    if mime.startswith("image/"):
        return "IMAGE"
    if mime.startswith("audio/"):
        return "AUDIO"
    if mime.startswith("video/"):
        return "VIDEO"
    if mime == "application/pdf":
        return "DOCUMENT"
    if mime.startswith("text/"):
        return "CODE" if "code" in mime or "javascript" in mime else "TEXT"
    if mime in ("application/json", "application/xml", "application/x-yaml"):
        return "CODE"
    return None


def _kind_from_ext(suffix: str) -> str | None:
    if suffix in _IMAGE_EXT:
        return "IMAGE"
    if suffix in _AUDIO_EXT:
        return "AUDIO"
    if suffix in _VIDEO_EXT:
        return "VIDEO"
    if suffix in _DOC_EXT:
        return "DOCUMENT"
    if suffix in _CODE_EXT:
        return "CODE"
    if suffix in _TEXT_EXT:
        return "TEXT"
    return None


def _from_magic(raw: bytes) -> tuple[str | None, dict[str, Any]]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "IMAGE", _png(raw)
    if raw.startswith(b"\xff\xd8\xff"):
        return "IMAGE", _jpeg(raw)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "IMAGE", _gif(raw)
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "IMAGE", _webp(raw)
    if raw[:2] == b"BM":
        return "IMAGE", _bmp(raw)
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return "AUDIO", _wav(raw)
    if raw[:4] == b"fLaC":
        return "AUDIO", _flac(raw)
    if raw[:3] == b"ID3" or raw[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "AUDIO", _mp3(raw)
    if raw[4:8] == b"ftyp":
        return "VIDEO", _mp4(raw)
    if raw.startswith(b"%PDF-"):
        return "DOCUMENT", _pdf(raw)
    return None, {}


def _png(raw: bytes) -> dict[str, Any]:
    if len(raw) < 24:
        return {}
    width, height = struct.unpack(">II", raw[16:24])
    return {"format": "png", "width": width, "height": height}


def _jpeg(raw: bytes) -> dict[str, Any]:
    index = 2
    while index + 9 < len(raw):
        if raw[index] != 0xFF:
            index += 1
            continue
        marker = raw[index + 1]
        if marker in (0xD8, 0xD9):
            index += 2
            continue
        length = struct.unpack(">H", raw[index + 2:index + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
            height, width = struct.unpack(">HH", raw[index + 5:index + 9])
            return {"format": "jpeg", "width": width, "height": height}
        index += 2 + length
    return {"format": "jpeg"}


def _gif(raw: bytes) -> dict[str, Any]:
    if len(raw) < 10:
        return {"format": "gif"}
    width, height = struct.unpack("<HH", raw[6:10])
    return {"format": "gif", "width": width, "height": height}


def _webp(raw: bytes) -> dict[str, Any]:
    chunk = raw[12:16]
    if chunk == b"VP8X" and len(raw) >= 30:
        width = int.from_bytes(raw[24:27], "little") + 1
        height = int.from_bytes(raw[27:30], "little") + 1
        return {"format": "webp", "width": width, "height": height}
    if chunk == b"VP8 " and len(raw) >= 30:
        width = struct.unpack("<H", raw[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", raw[28:30])[0] & 0x3FFF
        return {"format": "webp", "width": width, "height": height}
    return {"format": "webp"}


def _bmp(raw: bytes) -> dict[str, Any]:
    if len(raw) < 26:
        return {"format": "bmp"}
    width = struct.unpack("<i", raw[18:22])[0]
    height = struct.unpack("<i", raw[22:26])[0]
    return {"format": "bmp", "width": abs(width), "height": abs(height)}


def _wav(raw: bytes) -> dict[str, Any]:
    meta: dict[str, Any] = {"format": "wav"}
    channels = sample_rate = bits = data_size = None
    index = 12
    while index + 8 <= len(raw):
        chunk_id = raw[index:index + 4]
        chunk_size = struct.unpack("<I", raw[index + 4:index + 8])[0]
        body = index + 8
        if chunk_id == b"fmt " and chunk_size >= 16 and body + 16 <= len(raw):
            _, channels, sample_rate, _, _, bits = struct.unpack("<HHIIHH", raw[body:body + 16])
            meta.update({"channels": channels, "sample_rate_hz": sample_rate, "bits_per_sample": bits})
        elif chunk_id == b"data":
            data_size = chunk_size if chunk_size != 0xFFFFFFFF else len(raw) - body
            if channels and sample_rate and bits:
                meta["duration_seconds"] = round(
                    data_size / float(sample_rate * channels * (bits // 8)), 3
                )
            break
        index = body + chunk_size + (chunk_size % 2)
    return meta


def _flac(raw: bytes) -> dict[str, Any]:
    meta: dict[str, Any] = {"format": "flac"}
    if len(raw) < 42:
        return meta
    bits = int.from_bytes(raw[18:26], "big")
    sample_rate = (bits >> 44) & 0xFFFFF
    channels = ((bits >> 41) & 0x7) + 1
    total_samples = bits & 0xFFFFFFFFF
    meta.update({"sample_rate_hz": sample_rate, "channels": channels})
    if sample_rate:
        meta["duration_seconds"] = round(total_samples / sample_rate, 3)
    return meta


def _mp3(raw: bytes) -> dict[str, Any]:
    meta: dict[str, Any] = {"format": "mp3"}
    start = 0
    if raw[:3] == b"ID3" and len(raw) >= 10:
        size = (
            ((raw[6] & 0x7F) << 21)
            | ((raw[7] & 0x7F) << 14)
            | ((raw[8] & 0x7F) << 7)
            | (raw[9] & 0x7F)
        )
        start = 10 + size
    index = start
    while index + 4 <= len(raw) and raw[index] != 0xFF:
        index += 1
    if index + 4 > len(raw):
        return meta
    header = int.from_bytes(raw[index:index + 4], "big")
    version_bits = (header >> 19) & 0x3
    layer_bits = (header >> 17) & 0x3
    bitrate_index = (header >> 12) & 0xF
    rate_index = (header >> 10) & 0x3
    version = {3: 1, 2: 2, 0: 25}.get(version_bits)
    layer = {1: 3, 2: 2, 3: 1}.get(layer_bits)
    if version and layer and version == 1 and 0 < bitrate_index < 15:
        bitrate = _MP3_BITRATES[(1, layer)][bitrate_index] * 1000
        sample_rate = _MP3_RATES[version][rate_index] if rate_index < 3 else None
        audio_bytes = len(raw) - index
        if bitrate:
            meta["bitrate_kbps"] = bitrate // 1000
            meta["duration_seconds"] = round(audio_bytes * 8 / bitrate, 3)
        if sample_rate:
            meta["sample_rate_hz"] = sample_rate
    return meta


def _boxes(raw: bytes, start: int, end: int):
    index = start
    while index + 8 <= end:
        size = struct.unpack(">I", raw[index:index + 4])[0]
        box_type = raw[index + 4:index + 8]
        header = 8
        if size == 1:
            if index + 16 > end:
                return
            size = struct.unpack(">Q", raw[index + 8:index + 16])[0]
            header = 16
        elif size == 0:
            size = end - index
        if size < header or index + size > end:
            return
        yield box_type, index + header, index + size
        index += size


def _mp4(raw: bytes) -> dict[str, Any]:
    meta: dict[str, Any] = {"format": "mp4"}
    try:
        for box_type, body, box_end in _boxes(raw, 0, len(raw)):
            if box_type != b"moov":
                continue
            for child, child_body, child_end in _boxes(raw, body, box_end):
                if child == b"mvhd" and child_body + 20 <= child_end:
                    version = raw[child_body]
                    if version == 1 and child_body + 32 <= child_end:
                        timescale = struct.unpack(">I", raw[child_body + 20:child_body + 24])[0]
                        duration = struct.unpack(">Q", raw[child_body + 24:child_body + 32])[0]
                    else:
                        timescale = struct.unpack(">I", raw[child_body + 12:child_body + 16])[0]
                        duration = struct.unpack(">I", raw[child_body + 16:child_body + 20])[0]
                    if timescale:
                        meta["duration_seconds"] = round(duration / timescale, 3)
                if child == b"trak":
                    for track, track_body, track_end in _boxes(raw, child_body, child_end):
                        if track != b"tkhd":
                            continue
                        version = raw[track_body]
                        offset = 88 if version == 1 else 76
                        if track_body + offset + 8 <= track_end:
                            width = struct.unpack(">I", raw[track_body + offset:track_body + offset + 4])[0]
                            height = struct.unpack(">I", raw[track_body + offset + 4:track_body + offset + 8])[0]
                            if width and height:
                                meta["width"] = width >> 16
                                meta["height"] = height >> 16
    except (struct.error, IndexError):
        pass
    return meta


def _pdf(raw: bytes) -> dict[str, Any]:
    pages = len(re.findall(rb"/Type\s*/Page(?![s])", raw))
    meta: dict[str, Any] = {"format": "pdf"}
    if pages:
        meta["pages"] = pages
    return meta


def _text_stats(raw: bytes) -> dict[str, Any]:
    sample = raw[:262144]
    try:
        content = sample.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        content = sample.decode("latin-1", errors="ignore")
        encoding = "latin-1"
    return {
        "encoding": encoding,
        "chars": len(content),
        "lines": content.count("\n") + (1 if content and not content.endswith("\n") else 0),
        "words": len(content.split()),
    }
