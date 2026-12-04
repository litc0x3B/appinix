"""Source provider registry and dispatch."""

from __future__ import annotations

from typing import Any

from .base import ConfirmFn, PromptChoiceFn, ProviderError, ResolvedSource
from .github import make_github_get, parse_github_repo, resolve_github_source
from .url import resolve_url_source


def detect_source_from_target(
    target: str,
    *,
    provider: str = "auto",
    arch: str | None = None,
    asset_pattern: str | None = None,
    prerelease: bool = False,
) -> dict[str, Any]:
    """Build an initial source config dict from a CLI target string."""
    if provider == "github" or (provider == "auto" and parse_github_repo(target) is not None):
        repo = parse_github_repo(target)
        if repo is None:
            raise ProviderError(f"Could not parse GitHub repository from '{target}'.")
        cfg: dict[str, Any] = {"type": "github", "repo": repo}
        if arch:
            cfg["arch"] = arch
        if asset_pattern:
            cfg["assetPattern"] = asset_pattern
        if prerelease:
            cfg["prerelease"] = True
        return cfg

    if provider in ("auto", "url"):
        if not target.startswith(("http://", "https://")):
            raise ProviderError(
                f"Unrecognized target '{target}'. Expected owner/repo, GitHub URL, or http(s):// URL."
            )
        return {"type": "url", "url": target}

    raise ProviderError(f"Unknown provider '{provider}'.")


def resolve_source(
    source_cfg: dict[str, Any],
    *,
    github_token: str | None = None,
    prompt_choice: PromptChoiceFn | None = None,
    confirm: ConfirmFn | None = None,
    current_entry: dict[str, Any] | None = None,
    force_prerelease: bool = False,
    version_override: str | None = None,
) -> ResolvedSource:
    """Resolve a manifest `source` block using the registered provider."""
    source_type = source_cfg.get("type")
    if source_type == "github":
        resolved = resolve_github_source(
            source_cfg,
            http_get=make_github_get(github_token),
            prompt_choice=prompt_choice,
            confirm=confirm,
            current_entry=current_entry,
            force_prerelease=force_prerelease,
        )
        if version_override:
            return ResolvedSource(
                version=version_override,
                url=resolved.url,
                suggested_name=resolved.suggested_name,
                source=resolved.source,
                warnings=resolved.warnings,
                unchanged=resolved.unchanged,
            )
        return resolved

    if source_type == "url":
        return resolve_url_source(
            source_cfg,
            current_entry=current_entry,
            version_override=version_override,
        )

    raise ProviderError(f"Unsupported source type: {source_type!r}")
