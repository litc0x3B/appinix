"""Wrapper around `nix store prefetch-file` for SRI hash calculation."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class PrefetchResult:
    """Output of `nix store prefetch-file --json`."""

    hash: str
    store_path: str


def prefetch_url(url: str) -> PrefetchResult:
    """Download URL into the Nix store and return its SRI sha256 hash."""
    proc = subprocess.run(
        ["nix", "store", "prefetch-file", "--hash-type", "sha256", "--json", url],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stdout.strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"nix store prefetch-file failed for {url}: {err}")

    data = json.loads(proc.stdout)
    return PrefetchResult(hash=data["hash"], store_path=data["storePath"])
