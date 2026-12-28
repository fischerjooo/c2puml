"""Shared input decoders for C sources, configuration and saved models."""

from __future__ import annotations

from codecs import BOM_UTF16_BE, BOM_UTF16_LE, BOM_UTF32_BE, BOM_UTF32_LE
from pathlib import Path


def _decode(data: bytes) -> tuple[str, str]:
    if data.startswith((BOM_UTF32_BE, BOM_UTF32_LE)):
        return "utf-32", data.decode("utf-32")
    if data.startswith((BOM_UTF16_BE, BOM_UTF16_LE)):
        return "utf-16", data.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return encoding, data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return "latin-1", data.decode("latin-1")


def read_source(file_path: str | Path) -> str:
    with open(file_path, "rb") as stream:
        return decode_source(stream.read())


def decode_source(data: bytes) -> str:
    """Decode C input consistently across files and binary streams."""
    # ASCII has no byte order mark and needs no encoding detection.
    return data.decode("ascii") if data.isascii() else _decode(data)[1]


def detect_file_encoding(file_path: Path) -> str:
    return _decode(file_path.read_bytes())[0]


def unique_mapping(pairs):
    """Preserve mapping order and reject silent key overwrites at decode time."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key!r}")
        result[key] = value
    return result
