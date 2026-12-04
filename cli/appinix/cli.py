"""CLI entrypoint for appinix."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from .config import load_config, resolve_github_token, resolve_manifest_path
from .manifest import load_manifest, save_manifest
from .prefetch import prefetch_url
from .providers import detect_source_from_target, resolve_source
from .providers.base import ProviderError

_APP_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]*$")


def _validate_app_name(name: str) -> str:
    """Validate an explicit app key/pname for Nix derivations and binary names."""
    if not _APP_NAME_RE.fullmatch(name):
        raise SystemExit(
            f"Invalid app name '{name}': expected letters, digits, '_', '.', '+', '-' "
            "(cannot start with '-' or '.')."
        )
    return name


def _terminal_choose(prompt: str, options: list[str]) -> int:
    print(prompt, file=sys.stderr)
    for idx, opt in enumerate(options, start=1):
        print(f"  [{idx}] {opt}", file=sys.stderr)
    while True:
        raw = input(f"Enter number (1-{len(options)}): ").strip()
        if raw.isdigit():
            num = int(raw)
            if 1 <= num <= len(options):
                return num - 1
        print("Invalid selection, try again.", file=sys.stderr)


def _terminal_confirm(prompt: str) -> bool:
    ans = input(f"{prompt} [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def _validate_tags(
    tags: list[str] | None,
    config: dict[str, Any],
    *,
    no_input: bool,
) -> None:
    """Validate requested --tag values against config.knownTags if configured."""
    if not tags:
        return
    known = config.get("knownTags")
    if known is None:
        return

    unknown = [t for t in tags if t not in known]
    if not unknown:
        return

    known_str = ", ".join(known)
    bad_str = ", ".join(unknown)
    if no_input:
        raise SystemExit(
            f"Unknown tag(s): {bad_str}. Known tags: {known_str}."
        )
    if not _terminal_confirm(
        f"Unknown tag(s): {bad_str} (known: {known_str}). Continue anyway?"
    ):
        raise SystemExit("Aborted due to unknown tag.")


def _cmd_add(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    _validate_tags(args.tags, config, no_input=args.no_input)
    manifest = load_manifest(manifest_path)

    source_cfg = detect_source_from_target(
        args.target,
        provider=args.provider,
        arch=args.arch,
        asset_pattern=args.asset,
        prerelease=args.prerelease,
    )
    token = resolve_github_token(args.token_file, config)

    resolved = resolve_source(
        source_cfg,
        github_token=token,
        prompt_choice=None if args.no_input else _terminal_choose,
        confirm=None if args.no_input else _terminal_confirm,
        force_prerelease=args.prerelease,
        version_override=args.version,
    )
    for warning in resolved.warnings:
        print(f"warning: {warning}", file=sys.stderr)

    name = _validate_app_name(args.name) if args.name is not None else resolved.suggested_name
    if name in manifest["apps"] and not args.force:
        raise SystemExit(f"App '{name}' already exists in {manifest_path}. Pass --force to overwrite.")

    print(f"Prefetching {name} {resolved.version} from {resolved.url}...", file=sys.stderr)
    prefetched = prefetch_url(resolved.url)

    entry: dict[str, Any] = {
        "version": resolved.version,
        "url": resolved.url,
        "hash": prefetched.hash,
    }
    if args.tags:
        entry["tags"] = args.tags
    if not args.manual:
        entry["source"] = resolved.source

    if args.dry_run:
        print(json.dumps({name: entry}, indent=2, ensure_ascii=False))
        return 0

    manifest["apps"][name] = entry
    save_manifest(manifest_path, manifest)
    print(f"Added '{name}' ({resolved.version}) to {manifest_path}.")
    return 0


def _cmd_update(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    manifest = load_manifest(manifest_path)
    apps: dict[str, Any] = manifest["apps"]

    targets = args.names or list(apps.keys())
    unknown = [n for n in targets if n not in apps]
    if unknown:
        raise SystemExit(f"Unknown app(s) in manifest: {', '.join(unknown)}")

    token = resolve_github_token(args.token_file, config)
    prompt_fn = None if args.no_input else _terminal_choose
    confirm_fn = None if args.no_input else _terminal_confirm

    updated_count = 0
    errors = 0

    for name in targets:
        entry = apps[name]
        source_cfg = entry.get("source")
        if not source_cfg or source_cfg.get("type") == "manual":
            print(f"[skip] {name}: manual entry")
            continue

        try:
            resolved = resolve_source(
                source_cfg,
                github_token=token,
                prompt_choice=prompt_fn,
                confirm=confirm_fn,
                current_entry=entry,
                force_prerelease=args.prerelease,
            )
            for warning in resolved.warnings:
                print(f"warning ({name}): {warning}", file=sys.stderr)

            if resolved.unchanged:
                print(f"[ok]   {name}: {entry.get('version')} (up to date)")
                continue

            print(
                f"[fetch] {name}: {entry.get('version')} -> {resolved.version} ({resolved.url})",
                file=sys.stderr,
            )
            prefetched = prefetch_url(resolved.url)
            if prefetched.hash == entry.get("hash") and resolved.url == entry.get("url"):
                entry["source"] = resolved.source
                print(f"[ok]   {name}: content hash unchanged ({entry.get('version')})")
                continue

            updated_count += 1
            if args.dry_run:
                print(
                    f"[plan] {name}: {entry.get('version')} -> {resolved.version} "
                    f"(hash {prefetched.hash})"
                )
                continue

            entry["version"] = resolved.version
            entry["url"] = resolved.url
            entry["hash"] = prefetched.hash
            entry["source"] = resolved.source
            print(f"[upd]  {name}: {resolved.version}")
        except ProviderError as exc:
            errors += 1
            print(f"[err]  {name}: {exc}", file=sys.stderr)

    if updated_count > 0 and not args.dry_run:
        save_manifest(manifest_path, manifest)

    return 1 if errors else 0


def _cmd_list(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    manifest = load_manifest(manifest_path)
    default_tag = config.get("defaultTag", "common")

    for name, entry in manifest["apps"].items():
        src_type = (entry.get("source") or {}).get("type", "manual")
        tags = entry.get("tags") or [f"{default_tag} (default)"]
        print(f"{name:24} {entry.get('version', '?'):16} [{src_type:6}] tags={','.join(tags)}")
    return 0


def _cmd_remove(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    manifest = load_manifest(manifest_path)

    removed = []
    for name in args.names:
        if name in manifest["apps"]:
            del manifest["apps"][name]
            removed.append(name)
        else:
            print(f"warning: '{name}' not found in {manifest_path}", file=sys.stderr)

    if removed:
        save_manifest(manifest_path, manifest)
        print(f"Removed: {', '.join(removed)}")
    return 0


def _cmd_rename(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    manifest = load_manifest(manifest_path)
    apps: dict[str, Any] = manifest["apps"]

    old_name = args.old_name
    if old_name not in apps:
        raise SystemExit(f"Unknown app '{old_name}' in {manifest_path}")

    new_name = _validate_app_name(args.new_name)
    if old_name == new_name:
        print(f"'{old_name}' is already named '{new_name}'.")
        return 0

    if new_name in apps and not args.force:
        raise SystemExit(
            f"App '{new_name}' already exists in {manifest_path}. Pass --force to overwrite."
        )

    manifest["apps"] = {
        (new_name if k == old_name else k): v
        for k, v in apps.items()
        if k != new_name or k == old_name
    }
    entry = manifest["apps"][new_name]
    if entry.get("pname") == old_name:
        entry["pname"] = new_name

    save_manifest(manifest_path, manifest)
    print(f"Renamed '{old_name}' -> '{new_name}' in {manifest_path}.")
    return 0


def _cmd_tags(args: argparse.Namespace, config: dict[str, Any]) -> int:
    manifest_path = resolve_manifest_path(args.manifest, config)
    manifest = load_manifest(manifest_path)
    apps: dict[str, Any] = manifest["apps"]

    if args.name not in apps:
        raise SystemExit(f"Unknown app '{args.name}' in {manifest_path}")

    entry = apps[args.name]
    default_tag = config.get("defaultTag", "common")
    has_positional = bool(args.tags)
    has_mutations = bool(args.add or args.remove)

    if args.reset and (has_positional or has_mutations):
        raise SystemExit("Cannot combine --reset with explicit tags, --add, or --remove.")
    if has_positional and has_mutations:
        raise SystemExit("Cannot combine positional tags with --add or --remove.")

    if not args.reset and not has_positional and not has_mutations:
        if "tags" in entry:
            print(f"{args.name}: {', '.join(entry['tags']) or '(none)'}")
        else:
            print(f"{args.name}: {default_tag} (default)")
        return 0

    if args.reset:
        entry.pop("tags", None)
        save_manifest(manifest_path, manifest)
        print(f"{args.name}: reset to default ({default_tag})")
        return 0

    if has_positional:
        _validate_tags(args.tags, config, no_input=args.no_input)
        new_tags = list(dict.fromkeys(args.tags))
    else:
        _validate_tags(args.add, config, no_input=args.no_input)
        current = list(entry.get("tags", [default_tag]))
        for tag in args.add:
            if tag not in current:
                current.append(tag)
        new_tags = [t for t in current if t not in args.remove]

    entry["tags"] = new_tags
    save_manifest(manifest_path, manifest)
    print(f"{args.name}: {', '.join(new_tags) or '(none)'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="appinix",
        description="Manage declarative AppImage manifests for Nix Home Manager.",
    )
    parser.add_argument("--manifest", type=Path, default=None, help="Path to manifest JSON file.")
    parser.add_argument("--config", type=Path, default=None, help="Path to CLI config JSON.")
    parser.add_argument("--token-file", type=Path, default=None, help="Path to GitHub token file.")
    parser.add_argument(
        "--no-input",
        action="store_true",
        help="Disable interactive prompts (fail on ambiguity).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Add an AppImage from GitHub or direct URL.")
    p_add.add_argument("target", help="GitHub repo (owner/repo or URL) or direct AppImage URL.")
    p_add.add_argument("--name", default=None, help="Override package attribute/binary name.")
    p_add.add_argument(
        "--tag",
        dest="tags",
        action="append",
        default=None,
        help="Assign host tag (repeatable; omits field to use defaultTag if not passed).",
    )
    p_add.add_argument("--asset", default=None, help="Glob pattern to select a release asset.")
    p_add.add_argument("--arch", default=None, help="Target architecture (default: host machine).")
    p_add.add_argument("--prerelease", action="store_true", help="Allow prerelease versions.")
    p_add.add_argument(
        "--provider",
        choices=("auto", "github", "url"),
        default="auto",
        help="Source provider selection.",
    )
    p_add.add_argument("--version", default=None, help="Override detected version string.")
    p_add.add_argument("--manual", action="store_true", help="Omit source block (disable updates).")
    p_add.add_argument("--force", action="store_true", help="Overwrite existing app entry.")
    p_add.add_argument("--dry-run", action="store_true", help="Print JSON entry without writing.")

    p_upd = sub.add_parser("update", help="Update tracked AppImage entries.")
    p_upd.add_argument("names", nargs="*", help="Specific app names to update (default: all).")
    p_upd.add_argument("--prerelease", action="store_true", help="Allow prereleases during check.")
    p_upd.add_argument("--dry-run", action="store_true", help="Show pending updates without writing.")

    sub.add_parser("list", help="List AppImage entries in the manifest.")

    p_rm = sub.add_parser("remove", help="Remove AppImage entries from the manifest.")
    p_rm.add_argument("names", nargs="+", help="App names to remove.")

    p_rename = sub.add_parser("rename", help="Rename an existing app in the manifest.")
    p_rename.add_argument("old_name", help="Current app name in the manifest.")
    p_rename.add_argument("new_name", help="New package attribute/binary name.")
    p_rename.add_argument("--force", action="store_true", help="Overwrite target name if it exists.")

    p_tags = sub.add_parser("tags", help="View or modify tags for an existing app.")
    p_tags.add_argument("name", help="App name in the manifest.")
    p_tags.add_argument("tags", nargs="*", help="Replace tags with the given list.")
    p_tags.add_argument("--add", action="append", default=[], help="Add tag (repeatable).")
    p_tags.add_argument("--remove", action="append", default=[], help="Remove tag (repeatable).")
    p_tags.add_argument(
        "--reset",
        action="store_true",
        help="Remove explicit tags field so defaultTag applies.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = load_config(args.config)

    try:
        if args.command == "add":
            return _cmd_add(args, config)
        if args.command == "update":
            return _cmd_update(args, config)
        if args.command == "list":
            return _cmd_list(args, config)
        if args.command == "remove":
            return _cmd_remove(args, config)
        if args.command == "rename":
            return _cmd_rename(args, config)
        if args.command == "tags":
            return _cmd_tags(args, config)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
