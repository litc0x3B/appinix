#!/usr/bin/env python3
"""Unpack SquashFS (Type 1/2) or DwarFS (including SquashFS-sidecar) AppImages."""

from __future__ import annotations

import argparse
import os
import struct
import subprocess
from pathlib import Path

ELF_MAGIC = b"\x7fELF"
SQFS_MAGIC = b"hsqs"
DWARFS_MAGIC = b"DWARFS"
SQFS_SUPERBLOCK_SIZE = 96
METADATA_SLOT_SIZE = 128 * 1024
DWARFS_HEADER_SIZE = 8
DWARFS_MAJOR_VERSION = 2
DWARFS_MINOR_VERSION_MAX = 10


def get_payload_offset(path: Path) -> int | None:
    """Return byte offset immediately after ELF section headers, or None if not ELF."""
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        ident = handle.read(16)
        if len(ident) < 16 or ident[:4] != ELF_MAGIC:
            return None

        elf_class = ident[4]
        elf_data = ident[5]
        endian = ">" if elf_data == 2 else "<"

        if elf_class == 2:
            if file_size < 64:
                return None
            handle.seek(40)
            (e_shoff,) = struct.unpack(f"{endian}Q", handle.read(8))
            handle.seek(58)
            e_shentsize, e_shnum = struct.unpack(f"{endian}HH", handle.read(4))
        elif elf_class == 1:
            if file_size < 52:
                return None
            handle.seek(32)
            (e_shoff,) = struct.unpack(f"{endian}I", handle.read(4))
            handle.seek(46)
            e_shentsize, e_shnum = struct.unpack(f"{endian}HH", handle.read(4))
        else:
            return None

    offset = e_shoff + e_shentsize * e_shnum
    if offset <= 0 or offset >= file_size:
        return None
    return offset


def is_valid_dwarfs_header(header: bytes) -> bool:
    """Validate DwarFS header magic and major/minor version bytes."""
    if len(header) < DWARFS_HEADER_SIZE or not header.startswith(DWARFS_MAGIC):
        return False
    major, minor = header[6], header[7]
    return major == DWARFS_MAJOR_VERSION and minor <= DWARFS_MINOR_VERSION_MAX


def detect_payload(path: Path) -> tuple[str, int | None]:
    """Detect payload format ('dwarfs', 'squashfs', or 'unknown') and byte offset."""
    offset = get_payload_offset(path)
    if offset is None:
        return "unknown", None

    file_size = path.stat().st_size
    with path.open("rb") as handle:
        handle.seek(offset)
        header = handle.read(DWARFS_HEADER_SIZE)

        if is_valid_dwarfs_header(header):
            return "dwarfs", offset

        if header.startswith(SQFS_MAGIC):
            # Check for Anylinux/uruntime 128 KiB SquashFS metadata sidecar before DwarFS.
            if offset + METADATA_SLOT_SIZE + DWARFS_HEADER_SIZE <= file_size:
                handle.seek(offset)
                superblock = handle.read(SQFS_SUPERBLOCK_SIZE)
                if len(superblock) == SQFS_SUPERBLOCK_SIZE:
                    (bytes_used,) = struct.unpack_from("<Q", superblock, 40)
                    if SQFS_SUPERBLOCK_SIZE <= bytes_used <= METADATA_SLOT_SIZE:
                        padding_len = METADATA_SLOT_SIZE - bytes_used
                        handle.seek(offset + bytes_used)
                        padding = handle.read(padding_len)
                        dwarfs_hdr = handle.read(DWARFS_HEADER_SIZE)
                        if (
                            len(padding) == padding_len
                            and not any(padding)
                            and is_valid_dwarfs_header(dwarfs_hdr)
                        ):
                            return "dwarfs", offset + METADATA_SLOT_SIZE
            return "squashfs", offset

    return "unknown", offset


def extract_dwarfs(src: Path, out: Path, offset: int | None, dwarfsextract: str) -> None:
    """Extract a DwarFS AppImage payload using dwarfsextract."""
    out.mkdir(parents=True, exist_ok=True)
    offset_arg = str(offset) if offset is not None else "auto"

    for pattern in ("**", "*"):
        proc = subprocess.run(
            [
                dwarfsextract,
                "-i",
                str(src),
                "-O",
                offset_arg,
                "--pattern",
                pattern,
                "-o",
                str(out),
                "--log-level=error",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and any(out.iterdir()):
            return
        last_err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"

    raise RuntimeError(f"dwarfsextract failed for {src}: {last_err}")


def extract_appimage(src: Path, out: Path, appimage_exec: str, dwarfsextract: str) -> None:
    """Detect AppImage filesystem format and extract into `out`."""
    fmt, offset = detect_payload(src)
    if fmt == "dwarfs":
        extract_dwarfs(src, out, offset, dwarfsextract)
        return

    # Fall back to standard nixpkgs appimage-exec.sh -x for SquashFS Type 1/2.
    # appimage-exec.sh expects `out` not to exist beforehand.
    if out.exists():
        raise RuntimeError(f"Output directory already exists before squashfs extract: {out}")
    subprocess.run([appimage_exec, "-x", str(out), str(src)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--appimage-exec", required=True)
    parser.add_argument("--dwarfsextract", required=True)
    args = parser.parse_args()

    extract_appimage(args.src, args.out, args.appimage_exec, args.dwarfsextract)


if __name__ == "__main__":
    main()
