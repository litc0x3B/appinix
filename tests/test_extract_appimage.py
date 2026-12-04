"""Tests for lib/extract_appimage.py."""

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import extract_appimage


def _make_fake_elf64(payload_offset: int) -> bytes:
    """Create a minimal ELF64 header whose section table ends at payload_offset."""
    # Place 1 section header of 64 bytes ending at payload_offset.
    e_shentsize = 64
    e_shnum = 1
    e_shoff = payload_offset - e_shentsize
    buf = bytearray(payload_offset)
    buf[0:4] = b"\x7fELF"
    buf[4] = 2  # ELF64
    buf[5] = 1  # little-endian
    struct.pack_into("<Q", buf, 40, e_shoff)
    struct.pack_into("<HH", buf, 58, e_shentsize, e_shnum)
    return bytes(buf)


class ExtractAppImageTests(unittest.TestCase):
    def test_detect_plain_dwarfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plain-dwarfs.AppImage"
            elf = _make_fake_elf64(1024)
            p.write_bytes(elf + b"DWARFS\x02\x05" + b"\x00" * 64)

            fmt, offset = extract_appimage.detect_payload(p)
            self.assertEqual(fmt, "dwarfs")
            self.assertEqual(offset, 1024)

    def test_detect_squashfs_sidecar_before_dwarfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sidecar.AppImage"
            elf = _make_fake_elf64(2048)
            bytes_used = 4096
            sqfs = bytearray(bytes_used)
            sqfs[0:4] = b"hsqs"
            struct.pack_into("<Q", sqfs, 40, bytes_used)
            padding = b"\x00" * (extract_appimage.METADATA_SLOT_SIZE - bytes_used)
            dwarfs = b"DWARFS\x02\x05" + b"\x00" * 64
            p.write_bytes(elf + bytes(sqfs) + padding + dwarfs)

            fmt, offset = extract_appimage.detect_payload(p)
            self.assertEqual(fmt, "dwarfs")
            self.assertEqual(offset, 2048 + extract_appimage.METADATA_SLOT_SIZE)

    def test_detect_regular_squashfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "regular.AppImage"
            elf = _make_fake_elf64(2048)
            sqfs = bytearray(256)
            sqfs[0:4] = b"hsqs"
            struct.pack_into("<Q", sqfs, 40, 256)
            p.write_bytes(elf + bytes(sqfs))

            fmt, offset = extract_appimage.detect_payload(p)
            self.assertEqual(fmt, "squashfs")
            self.assertEqual(offset, 2048)

    def test_dispatch_calls_dwarfsextract_with_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "app.AppImage"
            out = root / "out"
            p.write_bytes(_make_fake_elf64(1024) + b"DWARFS\x02\x05" + b"\x00" * 32)

            def fake_run(cmd, **_kwargs):
                out_dir = Path(cmd[cmd.index("-o") + 1])
                (out_dir / "AppRun").write_text("#!/bin/sh\n", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch("extract_appimage.subprocess.run", side_effect=fake_run) as run_mock:
                extract_appimage.extract_appimage(p, out, "appimage-exec.sh", "dwarfsextract")

            run_mock.assert_called_once()
            cmd = run_mock.call_args[0][0]
            self.assertEqual(cmd[0], "dwarfsextract")
            self.assertIn("1024", cmd)


if __name__ == "__main__":
    unittest.main()
