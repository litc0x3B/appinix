"""Configuration and GitHub token resolution."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any


def default_config_path() -> Path:
    """Return the XDG config path for nix-appimage-helper."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "nix-appimage-helper" / "config.json"


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load JSON config if present; return empty dict otherwise."""
    path = config_path or default_config_path()
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_manifest_path(cli_manifest: Path | None, config: dict[str, Any]) -> Path:
    """Determine writable manifest path from CLI flag or config."""
    if cli_manifest is not None:
        return cli_manifest.expanduser()
    configured = config.get("manifestPath")
    if configured:
        return Path(configured).expanduser()
    raise SystemExit(
        "Manifest path is not configured. Pass --manifest PATH or set "
        "programs.nix-appimage-helper.manifestWritePath in Home Manager."
    )


def _read_token_file(raw_path: str | Path) -> str | None:
    path = Path(raw_path).expanduser()
    if not path.is_file():
        return None
    token = path.read_text(encoding="utf-8").strip()
    return token or None


def _read_nix_github_token() -> str | None:
    try:
        proc = subprocess.run(
            ["nix", "config", "show", "access-tokens"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if proc.returncode != 0:
        return None

    for item in proc.stdout.split():
        if item.startswith("github.com="):
            token = item.split("=", 1)[1].strip()
            if token:
                return token
    return None


def resolve_github_token(
    cli_token_file: Path | None,
    config: dict[str, Any],
) -> str | None:
    """Resolve GitHub token: env -> tokenFile -> nix access-tokens -> None."""
    env_token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if env_token:
        return env_token

    if cli_token_file is not None:
        token = _read_token_file(cli_token_file)
        if token is None:
            raise SystemExit(f"Token file not found or empty: {cli_token_file}")
        return token

    cfg_token_file = config.get("githubTokenFile")
    if cfg_token_file:
        token = _read_token_file(cfg_token_file)
        if token is not None:
            return token

    return _read_nix_github_token()
