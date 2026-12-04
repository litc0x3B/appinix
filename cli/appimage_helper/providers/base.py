"""Shared types and abstractions for AppImage source providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

PromptChoiceFn = Callable[[str, list[str]], int]
ConfirmFn = Callable[[str], bool]


class ProviderError(RuntimeError):
    """Raised when a release or AppImage asset cannot be resolved."""


@dataclass(frozen=True)
class ResolvedSource:
    """Resolved upstream artifact ready for prefetching into the Nix store."""

    version: str
    url: str
    suggested_name: str
    source: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    unchanged: bool = False
