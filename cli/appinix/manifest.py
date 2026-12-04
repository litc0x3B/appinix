"""JSON manifest read/write helpers and package naming utilities."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

_NAME_NOISE_RE = re.compile(
    r"(?:^|[-_.])(linux|x86_64|x86-64|x64|amd64|aarch64|arm64|appimage|v?\d+(?:\.\d+)+.*)$",
    re.IGNORECASE,
)


def load_manifest(path: Path) -> dict[str, Any]:
    """Load manifest from disk or return an empty v1 skeleton."""
    if not path.exists():
        return {"schemaVersion": SCHEMA_VERSION, "apps": {}}

    data = json.loads(path.read_text(encoding="utf-8"))
    if "apps" not in data or not isinstance(data["apps"], dict):
        raise ValueError(f"Invalid manifest format in {path}: missing 'apps' object")
    data.setdefault("schemaVersion", SCHEMA_VERSION)
    return data


def save_manifest(path: Path, data: dict[str, Any]) -> None:
    """Atomically write formatted JSON manifest to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def infer_app_name(raw_name: str) -> str:
    """Derive a clean lowercase Nix package identifier from a repo or filename."""
    stem = re.sub(r"\.appimage$", "", raw_name, flags=re.IGNORECASE)
    # Strip trailing version/arch/platform suffixes iteratively.
    while True:
        cleaned = _NAME_NOISE_RE.sub("", stem)
        if cleaned == stem or not cleaned:
            break
        stem = cleaned
    normalized = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return normalized or "appimage"
