"""Tests for manifest persistence, config, token priority, and CLI manual entries."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from appinix import cli, config, manifest


class ManifestAndConfigTests(unittest.TestCase):
    def test_infer_app_name(self) -> None:
        self.assertEqual(manifest.infer_app_name("Definer-0.5.2-linux-x64.AppImage"), "definer")
        self.assertEqual(
            manifest.infer_app_name("live-translator-companion-0.0.1-linux-x86_64.AppImage"),
            "live-translator-companion",
        )

    def test_save_and_load_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub/appimages.json"
            data = manifest.load_manifest(path)
            data["apps"]["definer"] = {
                "version": "0.5.2",
                "url": "https://example.com/Definer.AppImage",
                "hash": "sha256-abc=",
            }
            manifest.save_manifest(path, data)
            reloaded = manifest.load_manifest(path)
            self.assertEqual(reloaded["apps"]["definer"]["version"], "0.5.2")

    def test_token_priority_env_then_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            token_file = Path(tmp) / "token"
            token_file.write_text("file-token\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "env-token"}, clear=False):
                self.assertEqual(
                    config.resolve_github_token(token_file, {"githubTokenFile": str(token_file)}),
                    "env-token",
                )

            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "", "GH_TOKEN": ""}, clear=False):
                self.assertEqual(
                    config.resolve_github_token(None, {"githubTokenFile": str(token_file)}),
                    "file-token",
                )

    def test_update_skips_manual_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mpath = Path(tmp) / "appimages.json"
            manifest.save_manifest(
                mpath,
                {
                    "schemaVersion": 1,
                    "apps": {
                        "manual-no-source": {
                            "version": "1.0.0",
                            "url": "https://example.com/a.AppImage",
                            "hash": "sha256-aaa=",
                        },
                        "manual-explicit": {
                            "version": "2.0.0",
                            "url": "https://example.com/b.AppImage",
                            "hash": "sha256-bbb=",
                            "source": {"type": "manual"},
                        },
                    },
                },
            )
            rc = cli.main(["--manifest", str(mpath), "update"])
            self.assertEqual(rc, 0)

    def test_add_rejects_unknown_tag_in_no_input_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            mpath = root / "appimages.json"
            cfg_path.write_text(
                '{"manifestPath": "' + str(mpath) + '", "knownTags": ["common", "desktop"]}',
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit) as ctx:
                cli.main(
                    [
                        "--config",
                        str(cfg_path),
                        "--no-input",
                        "add",
                        "org/repo",
                        "--tag",
                        "deskotp",
                    ]
                )
            self.assertIn("deskotp", str(ctx.exception))

    def test_add_prompts_and_allows_unknown_tag_when_confirmed(self) -> None:
        with mock.patch("builtins.input", return_value="y"):
            cli._validate_tags(
                ["custom"],
                {"knownTags": ["common", "desktop"]},
                no_input=False,
            )
        with mock.patch("builtins.input", return_value="n"):
            with self.assertRaises(SystemExit):
                cli._validate_tags(
                    ["custom"],
                    {"knownTags": ["common", "desktop"]},
                    no_input=False,
                )

    def test_tags_subcommand_set_add_remove_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            mpath = root / "appimages.json"
            cfg_path.write_text(
                '{"manifestPath": "'
                + str(mpath)
                + '", "defaultTag": "common", "knownTags": ["common", "desktop", "laptop"]}',
                encoding="utf-8",
            )
            manifest.save_manifest(
                mpath,
                {
                    "schemaVersion": 1,
                    "apps": {
                        "lutris": {
                            "version": "0.5.23",
                            "url": "https://example.com/lutris.AppImage",
                            "hash": "sha256-aaa=",
                        }
                    },
                },
            )

            # Add tag onto implicit defaultTag -> ["common", "desktop"]
            self.assertEqual(
                cli.main(["--config", str(cfg_path), "tags", "lutris", "--add", "desktop"]),
                0,
            )
            self.assertEqual(
                manifest.load_manifest(mpath)["apps"]["lutris"]["tags"],
                ["common", "desktop"],
            )

            # Remove tag -> ["desktop"]
            self.assertEqual(
                cli.main(["--config", str(cfg_path), "tags", "lutris", "--remove", "common"]),
                0,
            )
            self.assertEqual(
                manifest.load_manifest(mpath)["apps"]["lutris"]["tags"],
                ["desktop"],
            )

            # Replace tags positionally -> ["laptop", "desktop"]
            self.assertEqual(
                cli.main(["--config", str(cfg_path), "tags", "lutris", "laptop", "desktop"]),
                0,
            )
            self.assertEqual(
                manifest.load_manifest(mpath)["apps"]["lutris"]["tags"],
                ["laptop", "desktop"],
            )

            # Reject unknown tag in --no-input mode
            with self.assertRaises(SystemExit):
                cli.main(
                    ["--config", str(cfg_path), "--no-input", "tags", "lutris", "unknown"]
                )

            # Reset removes explicit tags field
            self.assertEqual(
                cli.main(["--config", str(cfg_path), "tags", "lutris", "--reset"]),
                0,
            )
            self.assertNotIn("tags", manifest.load_manifest(mpath)["apps"]["lutris"])


if __name__ == "__main__":
    unittest.main()
