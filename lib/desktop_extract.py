#!/usr/bin/env python3
"""Extract and patch the primary .desktop entry and icons from an unpacked AppImage."""

from __future__ import annotations

import argparse
import os
import re
import shutil
from pathlib import Path

IMAGE_EXTS = (".png", ".svg", ".svgz", ".xpm", ".ico")
IMAGE_EXT_SET = set(IMAGE_EXTS)

EXEC_RE = re.compile(r'^(Exec\s*=\s*)("[^"]+"|\S+)(.*)$')
ICON_RE = re.compile(r"^Icon\s*=\s*(.+)$", re.IGNORECASE)
TRYEXEC_RE = re.compile(r"^TryExec\s*=", re.IGNORECASE)
NODISPLAY_RE = re.compile(r"^NoDisplay\s*=\s*true\s*$", re.IGNORECASE)
SECTION_RE = re.compile(r"^\[(.+)\]\s*$")


def is_hidden_desktop_entry(path: Path) -> bool:
    """Return True if the .desktop file sets NoDisplay=true."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return any(NODISPLAY_RE.match(line.strip()) for line in text.splitlines())


def find_desktop_file(contents: Path, override: str | None) -> Path | None:
    """Locate the primary .desktop file in the extracted AppImage directory."""
    if override:
        explicit = contents / override
        if explicit.is_file():
            return explicit

    candidates = [
        *sorted(contents.glob("*.desktop")),
        *sorted((contents / "usr/share/applications").glob("*.desktop")),
    ]
    for candidate in candidates:
        if candidate.is_file() and not is_hidden_desktop_entry(candidate):
            return candidate
    return None


def strip_image_ext(name: str) -> str:
    """Strip known image extension while keeping reverse-DNS dots intact."""
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_EXT_SET:
        return name[: -len(suffix)]
    return name


def parse_icon_names(lines: list[str], pname: str, override: str | None) -> tuple[str, str]:
    """Resolve raw icon basename and extensionless stem from override or desktop lines."""
    if override and Path(override).is_file():
        return Path(override).name, pname

    icon_val = override or ""
    if not icon_val:
        for line in lines:
            match = ICON_RE.match(line.strip())
            if match:
                icon_val = match.group(1).strip()
                break

    icon_base = Path(icon_val).name if icon_val else ""
    icon_stem = strip_image_ext(icon_base) or pname
    return icon_base, icon_stem


def detect_image_ext(path: Path) -> str:
    """Determine image file extension from suffix or magic bytes."""
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXT_SET:
        return suffix

    header = path.read_bytes()[:512]
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if b"<svg" in header.lower():
        return ".svg"
    if header.startswith(b"/* XPM"):
        return ".xpm"
    if header.startswith(b"\x00\x00\x01\x00"):
        return ".ico"
    return ".png"


def copy_file_readable(src: Path, dest: Path) -> None:
    """Copy a file (dereferencing symlinks) and ensure 0644 permissions."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src.resolve(), dest)
    dest.chmod(0o644)


def is_matching_icon_file(filename: str, icon_stem: str) -> bool:
    """Return True if filename is an image whose stem matches icon_stem."""
    return Path(filename).suffix.lower() in IMAGE_EXT_SET and strip_image_ext(filename) == icon_stem


def copy_theme_icons(contents: Path, out: Path, icon_stem: str) -> bool:
    """Copy valid hicolor/theme icons matching icon_stem, skipping 0x0 and theme caches."""
    icons_root = contents / "usr/share/icons"
    if not icons_root.is_dir():
        return False

    matched = False
    for dirpath, dirnames, filenames in os.walk(icons_root, followlinks=True):
        dirnames[:] = sorted(d for d in dirnames if d != "0x0")
        rel_dir = Path(dirpath).relative_to(icons_root)
        for filename in sorted(filenames):
            if not is_matching_icon_file(filename, icon_stem):
                continue
            src = Path(dirpath) / filename
            if not src.is_file():
                continue
            copy_file_readable(src, out / "share/icons" / rel_dir / filename)
            matched = True
    return matched


def copy_pixmaps(contents: Path, out: Path, icon_stem: str) -> bool:
    """Copy pixmap icons matching icon_stem into $out/share/pixmaps."""
    pixmaps_root = contents / "usr/share/pixmaps"
    if not pixmaps_root.is_dir():
        return False

    matched = False
    for entry in sorted(pixmaps_root.iterdir()):
        if not entry.is_file() or not is_matching_icon_file(entry.name, icon_stem):
            continue
        copy_file_readable(entry, out / "share/pixmaps" / entry.name)
        matched = True
    return matched


def install_fallback_icon(
    contents: Path,
    out: Path,
    icon_base: str,
    icon_stem: str,
    override: str | None,
) -> bool:
    """Install a fallback icon from explicit path, root icon, 0x0, or .DirIcon."""
    if override and Path(override).is_file():
        src = Path(override)
        ext = detect_image_ext(src)
        copy_file_readable(src, out / "share/pixmaps" / f"{icon_stem}{ext}")
        return True

    candidates: list[Path] = []
    if icon_base and Path(icon_base).suffix.lower() in IMAGE_EXT_SET:
        candidates.append(contents / icon_base)
    for ext in IMAGE_EXTS:
        candidates.append(contents / f"{icon_stem}{ext}")
    for ext in (".svg", ".png"):
        candidates.append(contents / "usr/share/icons/hicolor/0x0/apps" / f"{icon_stem}{ext}")
    candidates.append(contents / ".DirIcon")

    for candidate in candidates:
        if not candidate.is_file():
            continue
        resolved = candidate.resolve()
        if resolved.read_bytes()[:4] == b"\x7fELF":
            continue
        ext = detect_image_ext(resolved)
        copy_file_readable(resolved, out / "share/pixmaps" / f"{icon_stem}{ext}")
        return True
    return False


def rewrite_desktop_lines(
    lines: list[str],
    exec_target: str,
    icon_stem: str | None,
) -> list[str]:
    """Patch Exec=, drop TryExec=, and normalize Icon= in the [Desktop Entry] section."""
    result: list[str] = []
    current_section = ""
    saw_icon = False

    for raw in lines:
        line = raw.rstrip("\r\n")
        section_match = SECTION_RE.match(line.strip())
        if section_match:
            if current_section == "Desktop Entry" and icon_stem and not saw_icon:
                result.append(f"Icon={icon_stem}")
                saw_icon = True
            current_section = section_match.group(1)
            result.append(line)
            continue

        if current_section == "Desktop Entry" and TRYEXEC_RE.match(line):
            continue

        exec_match = EXEC_RE.match(line)
        if exec_match:
            result.append(f"{exec_match.group(1)}{exec_target}{exec_match.group(3)}")
            continue

        if current_section == "Desktop Entry" and icon_stem and ICON_RE.match(line):
            result.append(f"Icon={icon_stem}")
            saw_icon = True
            continue

        result.append(line)

    if current_section == "Desktop Entry" and icon_stem and not saw_icon:
        result.append(f"Icon={icon_stem}")

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contents", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pname", required=True)
    parser.add_argument("--desktop-file", default=None)
    parser.add_argument("--icon", default=None)
    args = parser.parse_args()

    desktop_src = find_desktop_file(args.contents, args.desktop_file)
    if desktop_src is None:
        return

    lines = desktop_src.read_text(encoding="utf-8", errors="replace").splitlines()
    icon_base, icon_stem = parse_icon_names(lines, args.pname, args.icon)

    if args.icon and Path(args.icon).is_file():
        installed_icon = install_fallback_icon(
            args.contents, args.out, icon_base, icon_stem, args.icon
        )
    else:
        installed_icon = copy_theme_icons(args.contents, args.out, icon_stem)
        installed_icon = copy_pixmaps(args.contents, args.out, icon_stem) or installed_icon
        if not installed_icon:
            installed_icon = install_fallback_icon(
                args.contents, args.out, icon_base, icon_stem, args.icon
            )

    patched_lines = rewrite_desktop_lines(
        lines,
        exec_target=str(args.out / "bin" / args.pname),
        icon_stem=icon_stem if installed_icon else None,
    )

    desktop_dest = args.out / "share/applications" / desktop_src.name
    desktop_dest.parent.mkdir(parents=True, exist_ok=True)
    desktop_dest.write_text("\n".join(patched_lines) + "\n", encoding="utf-8")
    desktop_dest.chmod(0o644)


if __name__ == "__main__":
    main()
