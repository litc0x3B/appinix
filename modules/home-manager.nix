{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.programs.appinix;

  mkAppImage = import ../lib/mk-appimage.nix { inherit pkgs lib; };
  defaultCliPackage = pkgs.callPackage ../cli { };

  rawManifest =
    if cfg.manifestFile != null then
      builtins.fromJSON (builtins.readFile cfg.manifestFile)
    else
      { };

  manifestApps = rawManifest.apps or { };

  # Merge manifest entries and manual extraApps; extraApps wins on name collision.
  allApps = manifestApps // cfg.extraApps;

  shouldInclude =
    name: app:
    let
      effectiveTags =
        if (app.tags or null) != null then
          app.tags
        else
          [ cfg.defaultTag ];
      hasTagMatch = lib.any (t: builtins.elem t cfg.tags) effectiveTags;
      explicitlyIncluded = builtins.elem name cfg.include;
      explicitlyExcluded = builtins.elem name cfg.exclude;
    in
    (hasTagMatch || explicitlyIncluded) && (!explicitlyExcluded);

  selectedApps = lib.filterAttrs shouldInclude allApps;

  toExtraPkgsFn =
    val:
    if val == null then
      (_: [ ])
    else if builtins.isFunction val then
      val
    else
      (_: val);

  joinNonEmpty = sep: parts: lib.concatStringsSep sep (builtins.filter (s: s != "") parts);

  buildApp =
    name: app:
    let
      rawOverride = cfg.overrides.${name} or { };
      cleanOverride = lib.filterAttrs (k: v: k != "_module" && v != null) rawOverride;
      resolvedMode =
        if (cleanOverride.mode or null) != null then
          cleanOverride.mode
        else if (app.mode or null) != null then
          app.mode
        else
          cfg.defaultMode;
      mergedExtraPkgs =
        p:
        (toExtraPkgsFn cfg.defaultExtraPkgs p)
        ++ (toExtraPkgsFn (app.extraPkgs or null) p)
        ++ (toExtraPkgsFn (cleanOverride.extraPkgs or null) p);
      mergedProfile = joinNonEmpty "\n" [
        cfg.defaultProfile
        (app.profile or "")
        (cleanOverride.profile or "")
      ];
      baseArgs = {
        pname = app.pname or name;
        version = app.version or "latest";
        url = app.url or null;
        hash = app.hash or null;
        src = app.src or null;
        mode = resolvedMode;
        extraPkgs = mergedExtraPkgs;
        profile = mergedProfile;
        desktopFile = app.desktopFile or null;
        icon = app.icon or null;
        extraInstallCommands = app.extraInstallCommands or "";
      };
    in
    mkAppImage (baseArgs // (removeAttrs cleanOverride [ "mode" "extraPkgs" "profile" ]));

  builtPackages = lib.mapAttrsToList buildApp selectedApps;

  cliConfig = lib.filterAttrs (_: v: v != null) {
    manifestPath = cfg.manifestWritePath;
    githubTokenFile = cfg.githubTokenFile;
    defaultTag = cfg.defaultTag;
    knownTags =
      if cfg.knownTags != null then
        lib.unique ([ cfg.defaultTag ] ++ cfg.knownTags)
      else
        null;
  };

  allowedTags =
    if cfg.knownTags != null then
      lib.unique ([ cfg.defaultTag ] ++ cfg.knownTags)
    else
      null;

  unknownHostTags =
    if allowedTags != null then
      lib.filter (t: !(builtins.elem t allowedTags)) cfg.tags
    else
      [ ];

  unknownAppTags =
    if allowedTags != null then
      lib.concatLists (
        lib.mapAttrsToList (
          name: app:
          let
            appTags = if (app.tags or null) != null then app.tags else [ ];
            bad = lib.filter (t: !(builtins.elem t allowedTags)) appTags;
          in
          map (t: "${name}:${t}") bad
        ) allApps
      )
    else
      [ ];

  mkBuildOptions =
    {
      isOverride,
      defaultName ? null,
    }:
    let
      opt =
        type: default: description:
        lib.mkOption {
          type = if isOverride then lib.types.nullOr type else type;
          default = if isOverride then null else default;
          inherit description;
        };
      nullOpt =
        type: description:
        lib.mkOption {
          type = lib.types.nullOr type;
          default = null;
          inherit description;
        };
    in
    {
      pname = opt lib.types.str defaultName "Package and binary name.";
      version = opt lib.types.str "latest" "Version label passed to appimageTools.";
      url = nullOpt lib.types.str "Download URL for pkgs.fetchurl (when src is not provided).";
      hash = nullOpt lib.types.str "Content hash for pkgs.fetchurl.";
      src = nullOpt lib.types.path "Optional pre-fetched AppImage source path/derivation.";
      mode = nullOpt (lib.types.enum [ "compat" "wrapper" ])
        "Execution mode ('compat' or 'wrapper'); defaults to programs.appinix.defaultMode.";
      extraPkgs = opt lib.types.anything (_: [ ])
        "Extra runtime packages (function `pkgs: [ ... ]` or list).";
      profile = opt lib.types.str "" "Shell snippet sourced inside the FHS wrapper.";
      desktopFile = nullOpt lib.types.str "Optional relative path to .desktop file inside the AppImage.";
      icon = nullOpt (lib.types.either lib.types.str lib.types.path)
        "Optional icon name or file path override.";
      extraInstallCommands = opt lib.types.str ""
        "Additional shell commands run after desktop/icon extraction.";
    };

  overrideSubmodule = lib.types.submodule {
    options = mkBuildOptions { isOverride = true; };
  };

  extraAppSubmodule = lib.types.submodule (
    { name, ... }:
    {
      options =
        (mkBuildOptions {
          isOverride = false;
          defaultName = name;
        })
        // {
          tags = lib.mkOption {
            type = lib.types.nullOr (lib.types.listOf lib.types.str);
            default = null;
            description = "Host selection tags; defaults to [ defaultTag ] when null.";
          };
        };
    }
  );
in
{
  options.programs.appinix = {
    enable = lib.mkEnableOption "declarative AppImage packages with desktop/icon extraction";

    package = lib.mkOption {
      type = lib.types.package;
      default = defaultCliPackage;
      defaultText = lib.literalExpression "pkgs.callPackage <appinix/cli> { }";
      description = "The appinix CLI package.";
    };

    installCli = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Whether to add the appinix CLI to home.packages.";
    };

    manifestFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      description = "Path to the JSON manifest file read during Nix evaluation.";
    };

    manifestWritePath = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Writable path in the local repository used by the CLI.";
    };

    githubTokenFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional path to a file containing a GitHub API token (read at CLI runtime).";
    };

    defaultTag = lib.mkOption {
      type = lib.types.str;
      default = "common";
      description = "Default tag assigned to manifest/extra apps when no explicit tags are set.";
    };

    defaultMode = lib.mkOption {
      type = lib.types.enum [ "compat" "wrapper" ];
      default = "compat";
      description = "Default execution mode for wrapped AppImages ('compat' mimics appimage-run env; 'wrapper' keeps raw wrapType2).";
    };

    defaultExtraPkgs = lib.mkOption {
      type = lib.types.anything;
      default = _: [ ];
      description = "Default extra runtime packages appended to every AppImage (function `pkgs: [ ... ]` or list).";
    };

    defaultProfile = lib.mkOption {
      type = lib.types.lines;
      default = "";
      description = "Default shell snippet prepended to every AppImage's profile inside the FHS wrapper.";
    };

    knownTags = lib.mkOption {
      type = lib.types.nullOr (lib.types.listOf lib.types.str);
      default = null;
      description = "Optional whitelist of valid tags checked against host/app tags and used by CLI validation.";
    };

    tags = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ cfg.defaultTag ];
      description = "Tags enabled for this host; apps matching any tag are installed.";
    };

    include = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "App names to force-include regardless of tags.";
    };

    exclude = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "App names to force-exclude even if their tags match.";
    };

    overrides = lib.mkOption {
      type = lib.types.attrsOf overrideSubmodule;
      default = { };
      description = "Per-app build attribute overrides passed to mkAppImage (e.g. mode, extraPkgs, profile, icon).";
    };

    extraApps = lib.mkOption {
      type = lib.types.attrsOf extraAppSubmodule;
      default = { };
      description = "Manually defined AppImages in Nix (not managed by the CLI updater).";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = lib.optionals (allowedTags != null) [
      {
        assertion = unknownHostTags == [ ];
        message =
          "programs.appinix.tags contains unknown tag(s): ${lib.concatStringsSep ", " unknownHostTags}. "
          + "Allowed tags: ${lib.concatStringsSep ", " allowedTags}.";
      }
      {
        assertion = unknownAppTags == [ ];
        message =
          "programs.appinix manifest/extraApps contain unknown tag(s): ${lib.concatStringsSep ", " unknownAppTags}. "
          + "Allowed tags: ${lib.concatStringsSep ", " allowedTags}.";
      }
    ];

    home.packages = builtPackages ++ lib.optional cfg.installCli cfg.package;

    xdg.configFile."appinix/config.json" = lib.mkIf (cliConfig != { }) {
      text = builtins.toJSON cliConfig;
    };
  };
}
