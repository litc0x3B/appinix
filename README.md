# appinix

Declarative AppImage management for Nix Home Manager:

- Supports both standard SquashFS (Type 1/2) and DwarFS AppImages (including `Anylinux` / `uruntime` images with a 128 KiB SquashFS metadata sidecar).
- Automatic `.desktop` and icon extraction (including `0x0` Electron icons and `.DirIcon` fallback).
- Single JSON manifest (`appimages.json`) with per-host tag filtering (`tags`, `defaultTag`, `include`, `exclude`).
- Per-app Nix build `overrides` and fully manual `extraApps`.
- Python CLI (`appinix`) for adding and updating AppImages from GitHub Releases (with pre-release/missing-asset fallback and smart architecture/asset selection) or direct URLs.

## Home Manager Usage

Add the flake input and import `homeModules.default`:

```nix
programs.appinix = {
  enable = true;
  manifestFile = ./appimages.json;
  manifestWritePath = "/home/user/Nixos/home/appimages.json";

  defaultTag = "common";
  defaultMode = "compat"; # or "wrapper" for raw wrapType2 env
  defaultExtraPkgs = pkgs: [ pkgs.icu ];
  defaultProfile = ''
    export NIXOS_OZONE_WL=1
  '';
  knownTags = [ "common" "desktop" "laptop" "vm" ];
  tags = [ "common" ];

  overrides.definer = {
    extraPkgs = pkgs: [ pkgs.libsecret ];
    # mode = "wrapper";
  };
};
```

In a host-specific Home Manager module:

```nix
programs.appinix = {
  tags = [ "desktop" ];
  include = [ "some-laptop-only-app" ];
  exclude = [ "unwanted-common-app" ];
};
```

## CLI Usage

```bash
# Add from GitHub repository
appinix add lumetrium/definer
appinix add https://github.com/jacknight/live-translator --name live-translator

# Add with specific host tag or asset pattern
appinix add owner/repo --tag desktop --asset "*qt6*.AppImage"

# Add from arbitrary direct URL (follows redirects)
appinix add https://example.com/MyApp-latest.AppImage

# Add manual entry (skipped by `update`)
appinix add https://example.com/App-1.0.AppImage --manual

# Update all tracked packages
appinix update

# List / rename / remove
appinix list
appinix rename old-name new-name
appinix remove definer

# View or change tags for an existing app
appinix tags lutris
appinix tags lutris desktop laptop
appinix tags lutris --add laptop --remove desktop
appinix tags lutris --reset
```

### GitHub Token Resolution Order

1. `GITHUB_TOKEN` or `GH_TOKEN` environment variable
2. `githubTokenFile` (via `--token-file` or `programs.appinix.githubTokenFile`)
3. Nix `access-tokens` (`nix config show access-tokens` -> `github.com=...`)
4. Anonymous requests (60 req/hr limit)
