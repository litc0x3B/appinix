"""Direct HTTP(S) URL provider with redirect and header checks."""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..manifest import infer_app_name
from .base import ProviderError, ResolvedSource

_VERSION_IN_NAME_RE = re.compile(r"(?:^|[-_v])(\d+\.\d+(?:\.\d+)*(?:[-+.~][A-Za-z0-9.]+)?)(?=[-_.]|\.appimage$)", re.IGNORECASE)
_CD_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', re.IGNORECASE)


def _probe_url(url: str) -> tuple[str, str | None, str | None, str | None]:
    """Perform HEAD (falling back to GET) to resolve redirects and headers."""
    headers = {"User-Agent": "nix-appimage-helper/0.1"}

    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                final_url = resp.geturl()
                etag = resp.headers.get("ETag")
                last_mod = resp.headers.get("Last-Modified")
                cd = resp.headers.get("Content-Disposition")
                filename = None
                if cd:
                    m = _CD_FILENAME_RE.search(cd)
                    if m:
                        filename = Path(urllib.parse.unquote(m.group(1))).name
                return final_url, filename, etag, last_mod
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 501):
                continue
            raise ProviderError(f"HTTP error {exc.code} probing {url}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"Network error probing {url}: {exc.reason}") from exc

    raise ProviderError(f"Failed to probe {url}")


def _extract_filename(final_url: str, cd_filename: str | None) -> str:
    if cd_filename:
        return cd_filename
    path = urllib.parse.urlparse(final_url).path
    name = Path(urllib.parse.unquote(path)).name
    return name or "app.AppImage"


def _extract_version_from_filename(filename: str) -> str:
    match = _VERSION_IN_NAME_RE.search(filename)
    if match:
        return match.group(1)
    return "latest"


def resolve_url_source(
    source_cfg: dict[str, Any],
    *,
    current_entry: dict[str, Any] | None = None,
    version_override: str | None = None,
) -> ResolvedSource:
    """Resolve an arbitrary AppImage URL, following redirects and checking HTTP headers."""
    origin_url = source_cfg["url"]
    final_url, cd_filename, etag, last_mod = _probe_url(origin_url)
    filename = _extract_filename(final_url, cd_filename)
    version = version_override or _extract_version_from_filename(filename)

    new_source: dict[str, Any] = {"type": "url", "url": origin_url}
    if etag:
        new_source["etag"] = etag
    if last_mod:
        new_source["lastModified"] = last_mod

    unchanged = False
    if current_entry is not None:
        cur_src = current_entry.get("source", {})
        same_url = current_entry.get("url") == final_url
        has_validators = bool(etag or last_mod)
        same_etag = etag is None or cur_src.get("etag") == etag
        same_mod = last_mod is None or cur_src.get("lastModified") == last_mod
        unchanged = same_url and has_validators and same_etag and same_mod

    return ResolvedSource(
        version=version,
        url=final_url,
        suggested_name=infer_app_name(filename),
        source=new_source,
        unchanged=unchanged,
    )
