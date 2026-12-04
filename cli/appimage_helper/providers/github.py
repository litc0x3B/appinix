"""GitHub Releases provider implementing fallback and asset selection."""

from __future__ import annotations

import fnmatch
import json
import platform
import re
import urllib.error
import urllib.request
from typing import Any, Callable

from ..manifest import infer_app_name
from .base import ConfirmFn, PromptChoiceFn, ProviderError, ResolvedSource

JsonGetFn = Callable[[str], tuple[int, Any]]

_ARCH_RULES: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "x86_64": (
        re.compile(r"(?:^|[-_.])(x86_64|x86-64|x64|amd64)(?=$|[-_.])", re.IGNORECASE),
        re.compile(
            r"(?:^|[-_.])(aarch64|arm64|armv7l?|armhf|arm|i[36]86|x86(?![-_]64)|riscv64|ppc64le|s390x)(?=$|[-_.])",
            re.IGNORECASE,
        ),
    ),
    "aarch64": (
        re.compile(r"(?:^|[-_.])(aarch64|arm64)(?=$|[-_.])", re.IGNORECASE),
        re.compile(
            r"(?:^|[-_.])(x86_64|x86-64|x64|amd64|armv7l?|armhf|i[36]86|x86(?![-_]64)|riscv64|ppc64le|s390x)(?=$|[-_.])",
            re.IGNORECASE,
        ),
    ),
}

_GITHUB_URL_RE = re.compile(
    r"^(?:https?://github\.com/|github:)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?(?:/(?:releases(?:/tag/[^/]+)?|tree/.*)?)?/?$"
)


def normalize_arch(raw_arch: str | None = None) -> str:
    """Normalize host or user-specified architecture name."""
    arch = (raw_arch or platform.machine() or "x86_64").lower()
    if arch in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    if arch in {"aarch64", "arm64"}:
        return "aarch64"
    return arch


def parse_github_repo(target: str) -> str | None:
    """Extract `owner/repo` from a GitHub shorthand or repo URL (excluding direct download URLs)."""
    if "/releases/download/" in target:
        return None
    match = _GITHUB_URL_RE.match(target.strip())
    if not match:
        return None
    return match.group(1)


def make_github_get(token: str | None) -> JsonGetFn:
    """Create an HTTP JSON GET function for the GitHub REST API."""

    def _get(url: str) -> tuple[int, Any]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "nix-appimage-helper/0.1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, json.loads(body)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return 404, None
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 403 and "rate limit" in detail.lower():
                raise ProviderError(
                    "GitHub API rate limit exceeded. Set GITHUB_TOKEN / GH_TOKEN or "
                    "configure programs.nix-appimage-helper.githubTokenFile."
                ) from exc
            raise ProviderError(f"GitHub API error {exc.code} for {url}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"Network error contacting GitHub ({url}): {exc.reason}") from exc

    return _get


def extract_version(tag_name: str, version_regex: str | None = None) -> str:
    """Extract clean package version from a GitHub release tag."""
    if version_regex:
        match = re.search(version_regex, tag_name)
        if not match:
            raise ProviderError(f"Tag '{tag_name}' did not match versionRegex '{version_regex}'")
        return match.group(1) if match.groups() else match.group(0)

    if re.match(r"^v\d", tag_name, re.IGNORECASE):
        return tag_name[1:]
    return tag_name


def infer_asset_pattern(filename: str, tag_name: str, version: str) -> str:
    """Replace version substrings with '*' to build a reusable glob pattern."""
    pattern = filename
    replacements = sorted({tag_name, version, version.lstrip("vV")}, key=len, reverse=True)
    for token in replacements:
        if token and token in pattern:
            pattern = pattern.replace(token, "*")
    return re.sub(r"\*+", "*", pattern)


def filter_assets(
    assets: list[dict[str, Any]],
    *,
    arch: str,
    asset_pattern: str | None = None,
    asset_regex: str | None = None,
) -> list[dict[str, Any]]:
    """Filter release assets to matching .AppImage files for the target architecture."""
    appimages = [a for a in assets if a.get("name", "").lower().endswith(".appimage")]
    if not appimages:
        return []

    filtered = appimages
    if asset_pattern:
        pat = asset_pattern.lower()
        filtered = [a for a in filtered if fnmatch.fnmatch(a["name"].lower(), pat)]
    if asset_regex:
        regex = re.compile(asset_regex)
        filtered = [a for a in filtered if regex.search(a["name"])]

    if not filtered:
        return []
    if (asset_pattern or asset_regex) and len(filtered) == 1:
        return filtered

    rules = _ARCH_RULES.get(arch)
    if not rules:
        return filtered
    own_re, foreign_re = rules

    compatible: list[dict[str, Any]] = []
    explicit_own: list[dict[str, Any]] = []
    for asset in filtered:
        stem = re.sub(r"\.appimage$", "", asset["name"], flags=re.IGNORECASE)
        if own_re.search(stem):
            explicit_own.append(asset)
            compatible.append(asset)
        elif not foreign_re.search(stem):
            compatible.append(asset)

    return explicit_own or compatible


def _find_release_and_assets(
    repo: str,
    http_get: JsonGetFn,
    *,
    arch: str,
    allow_prerelease: bool,
    asset_pattern: str | None,
    asset_regex: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], bool]:
    """Select the newest suitable release, falling back across /releases when needed."""
    warnings: list[str] = []
    skipped_tag: str | None = None

    if not allow_prerelease:
        status, latest = http_get(f"https://api.github.com/repos/{repo}/releases/latest")
        if status == 200 and latest:
            matches = filter_assets(
                latest.get("assets", []),
                arch=arch,
                asset_pattern=asset_pattern,
                asset_regex=asset_regex,
            )
            if matches:
                return latest, matches, warnings, False
            skipped_tag = latest.get("tag_name")

    status, releases = http_get(f"https://api.github.com/repos/{repo}/releases?per_page=20")
    if status == 404 or not releases:
        raise ProviderError(f"No releases found for GitHub repository '{repo}'.")

    fallback_pre: tuple[dict[str, Any], list[dict[str, Any]]] | None = None
    last_assets: list[str] = []

    for release in releases:
        if release.get("draft"):
            continue
        assets = release.get("assets", [])
        if not last_assets:
            last_assets = [a.get("name", "") for a in assets]

        matches = filter_assets(
            assets,
            arch=arch,
            asset_pattern=asset_pattern,
            asset_regex=asset_regex,
        )
        if not matches:
            if skipped_tag is None and not release.get("prerelease"):
                skipped_tag = release.get("tag_name")
            continue

        if release.get("prerelease") and not allow_prerelease:
            if fallback_pre is None:
                fallback_pre = (release, matches)
            continue

        if skipped_tag and skipped_tag != release.get("tag_name"):
            warnings.append(
                f"Latest release '{skipped_tag}' had no matching AppImage; "
                f"fell back to '{release.get('tag_name')}'."
            )
        return release, matches, warnings, bool(release.get("prerelease"))

    if fallback_pre is not None:
        rel, matches = fallback_pre
        return rel, matches, warnings, True

    available = ", ".join(last_assets) if last_assets else "none"
    raise ProviderError(
        f"No matching .AppImage asset found in recent releases of '{repo}' "
        f"(latest release assets: {available})."
    )


def resolve_github_source(
    source_cfg: dict[str, Any],
    *,
    http_get: JsonGetFn,
    prompt_choice: PromptChoiceFn | None = None,
    confirm: ConfirmFn | None = None,
    current_entry: dict[str, Any] | None = None,
    force_prerelease: bool = False,
) -> ResolvedSource:
    """Resolve version and AppImage asset URL from a GitHub repository."""
    repo = source_cfg["repo"]
    arch = normalize_arch(source_cfg.get("arch"))
    allow_prerelease = force_prerelease or bool(source_cfg.get("prerelease", False))
    asset_pattern = source_cfg.get("assetPattern")
    asset_regex = source_cfg.get("assetRegex")
    version_regex = source_cfg.get("versionRegex")

    release, matches, warnings, used_prerelease = _find_release_and_assets(
        repo,
        http_get,
        arch=arch,
        allow_prerelease=allow_prerelease,
        asset_pattern=asset_pattern,
        asset_regex=asset_regex,
    )

    if used_prerelease and not allow_prerelease:
        tag = release.get("tag_name", "unknown")
        if current_entry is not None:
            raise ProviderError(
                f"Only prerelease '{tag}' has an AppImage for '{repo}', "
                "and prerelease tracking is disabled."
            )
        if confirm is None or not confirm(
            f"No stable release with an AppImage found for '{repo}'. "
            f"Use prerelease '{tag}' instead?"
        ):
            raise ProviderError(
                f"Only prerelease '{tag}' contains an AppImage for '{repo}'. "
                "Re-run with --prerelease to accept it."
            )
        allow_prerelease = True

    tag_name = release["tag_name"]
    version = extract_version(tag_name, version_regex)

    chosen_pattern = asset_pattern
    if len(matches) == 1:
        chosen = matches[0]
    else:
        names = [a["name"] for a in matches]
        if prompt_choice is None:
            raise ProviderError(
                f"Multiple matching .AppImage assets in '{repo}' ({tag_name}): "
                f"{', '.join(names)}. Re-run interactively or pass --asset."
            )
        idx = prompt_choice(
            f"Select .AppImage asset for {repo} ({tag_name}):",
            names,
        )
        chosen = matches[idx]
        if not chosen_pattern and not asset_regex:
            chosen_pattern = infer_asset_pattern(chosen["name"], tag_name, version)

    url = chosen["browser_download_url"]
    new_source: dict[str, Any] = {"type": "github", "repo": repo}
    if allow_prerelease:
        new_source["prerelease"] = True
    if source_cfg.get("arch"):
        new_source["arch"] = arch
    if chosen_pattern:
        new_source["assetPattern"] = chosen_pattern
    if asset_regex:
        new_source["assetRegex"] = asset_regex
    if version_regex:
        new_source["versionRegex"] = version_regex
    if chosen.get("updated_at"):
        new_source["assetUpdatedAt"] = chosen["updated_at"]
    if chosen.get("digest"):
        new_source["assetDigest"] = chosen["digest"]

    unchanged = False
    if current_entry is not None:
        cur_src = current_entry.get("source", {})
        same_coords = (
            current_entry.get("version") == version and current_entry.get("url") == url
        )
        same_rolling = True
        if chosen.get("digest") and cur_src.get("assetDigest"):
            same_rolling = chosen["digest"] == cur_src["assetDigest"]
        elif chosen.get("updated_at") and cur_src.get("assetUpdatedAt"):
            same_rolling = chosen["updated_at"] == cur_src["assetUpdatedAt"]
        unchanged = same_coords and same_rolling

    repo_name = repo.split("/", 1)[1]
    return ResolvedSource(
        version=version,
        url=url,
        suggested_name=infer_app_name(repo_name),
        source=new_source,
        warnings=warnings,
        unchanged=unchanged,
    )
