"""Tests for lib/desktop_extract.py."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import desktop_extract


class DesktopExtractTests(unittest.TestCase):
    def test_skips_nodisplay_and_rewrites_desktop_and_hicolor_icon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            contents = root / "contents"
            out = root / "out"
            contents.mkdir()
            (contents / "usr/share/applications").mkdir(parents=True)
            (contents / "usr/share/icons/hicolor/512x512/apps").mkdir(parents=True)
            (contents / "usr/share/icons/Adwaita/16x16/actions").mkdir(parents=True)
            (contents / "usr/share/icons/Adwaita/icon-theme.cache").write_bytes(b"cache")
            (contents / "usr/share/icons/Adwaita/index.theme").write_text("[Icon Theme]\n", encoding="utf-8")
            (contents / "usr/share/icons/Adwaita/16x16/actions/other.png").write_bytes(b"other")

            (contents / "hidden.desktop").write_text(
                "[Desktop Entry]\nName=Hidden\nNoDisplay=true\nExec=AppRun\n",
                encoding="utf-8",
            )
            (contents / "usr/share/applications/com.example.App.desktop").write_text(
                "[Desktop Entry]\n"
                "Name=Example App\n"
                "Exec=AppRun %U\n"
                "TryExec=AppRun\n"
                "Icon=com.example.App\n"
                "Type=Application\n",
                encoding="utf-8",
            )
            png_bytes = b"\x89PNG\r\n\x1a\nfake-png"
            (contents / "usr/share/icons/hicolor/512x512/apps/com.example.App.png").write_bytes(
                png_bytes
            )

            desktop = desktop_extract.find_desktop_file(contents, None)
            self.assertIsNotNone(desktop)
            assert desktop is not None
            self.assertEqual(desktop.name, "com.example.App.desktop")

            lines = desktop.read_text(encoding="utf-8").splitlines()
            icon_base, icon_stem = desktop_extract.parse_icon_names(lines, "example", None)
            self.assertEqual(icon_stem, "com.example.App")

            ok = desktop_extract.copy_theme_icons(contents, out, icon_stem)
            self.assertTrue(ok)
            self.assertEqual(
                (out / "share/icons/hicolor/512x512/apps/com.example.App.png").read_bytes(),
                png_bytes,
            )
            self.assertFalse((out / "share/icons/Adwaita").exists())

            patched = desktop_extract.rewrite_desktop_lines(
                lines, exec_target="/nix/store/x/bin/example", icon_stem=icon_stem
            )
            self.assertIn("Exec=/nix/store/x/bin/example %U", patched)
            self.assertFalse(any(l.startswith("TryExec=") for l in patched))
            self.assertIn("Icon=com.example.App", patched)

    def test_0x0_skips_elf_binary_and_uses_png_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            contents = root / "contents"
            out = root / "out"
            contents.mkdir()
            (contents / "usr/share/icons/hicolor/0x0/apps").mkdir(parents=True)

            # ELF binary sharing the same stem as Icon=
            (contents / "my-app").write_bytes(b"\x7fELF...<svg>fake-in-binary")
            real_png = contents / "usr/share/icons/hicolor/0x0/apps/my-app.png"
            real_png.write_bytes(b"\x89PNG\r\n\x1a\nreal-icon")
            os.symlink("usr/share/icons/hicolor/0x0/apps/my-app.png", contents / "my-app.png")

            self.assertFalse(desktop_extract.copy_theme_icons(contents, out, "my-app"))
            self.assertTrue(
                desktop_extract.install_fallback_icon(contents, out, "my-app", "my-app", None)
            )
            dest = out / "share/pixmaps/my-app.png"
            self.assertTrue(dest.is_file())
            self.assertEqual(dest.read_bytes(), b"\x89PNG\r\n\x1a\nreal-icon")


if __name__ == "__main__":
    unittest.main()
