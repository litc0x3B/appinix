"""Unit tests for the GitHub Releases provider."""

from __future__ import annotations

import unittest
from typing import Any

from appimage_helper.providers.base import ProviderError
from appimage_helper.providers.github import (
    filter_assets,
    infer_asset_pattern,
    parse_github_repo,
    resolve_github_source,
)


def _asset(name: str, *, updated_at: str = "2026-01-01T00:00:00Z", digest: str | None = None) -> dict[str, Any]:
    obj: dict[str, Any] = {
        "name": name,
        "browser_download_url": f"https://github.com/org/app/releases/download/v1/{name}",
        "updated_at": updated_at,
    }
    if digest:
        obj["digest"] = digest
    return obj


class GitHubProviderTests(unittest.TestCase):
    def test_parse_github_repo(self) -> None:
        self.assertEqual(parse_github_repo("lumetrium/definer"), "lumetrium/definer")
        self.assertEqual(parse_github_repo("https://github.com/lumetrium/definer"), "lumetrium/definer")
        self.assertEqual(parse_github_repo("https://github.com/lumetrium/definer/releases"), "lumetrium/definer")
        self.assertIsNone(
            parse_github_repo("https://github.com/lumetrium/definer/releases/download/v1/App.AppImage")
        )

    def test_filter_assets_architecture_boundaries(self) -> None:
        assets = [
            _asset("CharmApp-1.0-linux-x86_64.AppImage"),
            _asset("CharmApp-1.0-linux-x86_64.AppImage.zsync"),
            _asset("CharmApp-1.0-linux-arm64.AppImage"),
            _asset("CharmApp-1.0-linux-i686.AppImage"),
            _asset("CharmApp-1.0-linux-x86.AppImage"),
        ]
        matched = filter_assets(assets, arch="x86_64")
        self.assertEqual([a["name"] for a in matched], ["CharmApp-1.0-linux-x86_64.AppImage"])

        matched_arm = filter_assets(assets, arch="aarch64")
        self.assertEqual([a["name"] for a in matched_arm], ["CharmApp-1.0-linux-arm64.AppImage"])

    def test_fallback_when_latest_has_no_appimage(self) -> None:
        responses = {
            "https://api.github.com/repos/org/app/releases/latest": (
                200,
                {
                    "tag_name": "v1.2.1",
                    "prerelease": False,
                    "draft": False,
                    "assets": [_asset("app-1.2.1.exe")],
                },
            ),
            "https://api.github.com/repos/org/app/releases?per_page=20": (
                200,
                [
                    {
                        "tag_name": "v1.2.1",
                        "prerelease": False,
                        "draft": False,
                        "assets": [_asset("app-1.2.1.exe")],
                    },
                    {
                        "tag_name": "v1.2.0",
                        "prerelease": False,
                        "draft": False,
                        "assets": [_asset("App-1.2.0-x86_64.AppImage")],
                    },
                ],
            ),
        }

        res = resolve_github_source(
            {"type": "github", "repo": "org/app", "arch": "x86_64"},
            http_get=lambda u: responses[u],
        )
        self.assertEqual(res.version, "1.2.0")
        self.assertIn("App-1.2.0-x86_64.AppImage", res.url)
        self.assertEqual(len(res.warnings), 1)

    def test_prerelease_only_repo_prompts_and_records_flag(self) -> None:
        responses = {
            "https://api.github.com/repos/org/beta/releases/latest": (404, None),
            "https://api.github.com/repos/org/beta/releases?per_page=20": (
                200,
                [
                    {
                        "tag_name": "v0.1.0-rc1",
                        "prerelease": True,
                        "draft": False,
                        "assets": [_asset("Beta-x64.AppImage")],
                    }
                ],
            ),
        }

        with self.assertRaises(ProviderError):
            resolve_github_source(
                {"type": "github", "repo": "org/beta", "arch": "x86_64"},
                http_get=lambda u: responses[u],
                confirm=lambda _: False,
            )

        res = resolve_github_source(
            {"type": "github", "repo": "org/beta", "arch": "x86_64"},
            http_get=lambda u: responses[u],
            confirm=lambda _: True,
        )
        self.assertEqual(res.version, "0.1.0-rc1")
        self.assertTrue(res.source["prerelease"])

    def test_multiple_variants_prompt_and_infer_pattern(self) -> None:
        responses = {
            "https://api.github.com/repos/org/qt/releases/latest": (
                200,
                {
                    "tag_name": "v2.3.4",
                    "prerelease": False,
                    "draft": False,
                    "assets": [
                        _asset("Tool-2.3.4-qt5-x86_64.AppImage"),
                        _asset("Tool-2.3.4-qt6-x86_64.AppImage"),
                    ],
                },
            ),
        }
        res = resolve_github_source(
            {"type": "github", "repo": "org/qt", "arch": "x86_64"},
            http_get=lambda u: responses[u],
            prompt_choice=lambda _p, opts: opts.index("Tool-2.3.4-qt6-x86_64.AppImage"),
        )
        self.assertEqual(res.source["assetPattern"], "Tool-*-qt6-x86_64.AppImage")
        self.assertEqual(infer_asset_pattern("Tool-v2.3.4-qt6.AppImage", "v2.3.4", "2.3.4"), "Tool-*-qt6.AppImage")

    def test_rolling_release_detects_asset_change(self) -> None:
        responses = {
            "https://api.github.com/repos/org/nightly/releases/latest": (
                200,
                {
                    "tag_name": "continuous",
                    "prerelease": False,
                    "draft": False,
                    "assets": [_asset("Nightly-x86_64.AppImage", updated_at="2026-02-01T00:00:00Z", digest="sha256:new")],
                },
            )
        }
        current = {
            "version": "continuous",
            "url": "https://github.com/org/app/releases/download/v1/Nightly-x86_64.AppImage",
            "source": {
                "type": "github",
                "repo": "org/nightly",
                "assetUpdatedAt": "2026-01-01T00:00:00Z",
                "assetDigest": "sha256:old",
            },
        }
        res = resolve_github_source(
            current["source"],
            http_get=lambda u: responses[u],
            current_entry=current,
        )
        self.assertFalse(res.unchanged)


if __name__ == "__main__":
    unittest.main()
