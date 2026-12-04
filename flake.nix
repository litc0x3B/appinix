{
  description = "Declarative AppImage packaging, desktop integration, and CLI manifest helper";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems =
        f: nixpkgs.lib.genAttrs systems (system: f (import nixpkgs { inherit system; }));
    in
    {
      lib = {
        mkAppImage = pkgs: import ./lib/mk-appimage.nix { inherit pkgs; inherit (pkgs) lib; };
      };

      packages = forAllSystems (pkgs: rec {
        appinix = pkgs.callPackage ./cli { };
        default = appinix;
      });

      homeModules.default = import ./modules/home-manager.nix;

      checks = forAllSystems (pkgs: {
        cli-and-extractor-tests = pkgs.runCommand "appinix-python-tests"
          {
            nativeBuildInputs = [ pkgs.python3 ];
          }
          ''
            export PYTHONPATH="${./cli}:${./lib}"
            python3 -m unittest discover -s "${./tests}" -v
            touch "$out"
          '';

        module-eval-test =
          let
            lib = pkgs.lib;
            sampleManifest = pkgs.writeText "sample-appimages.json" (
              builtins.toJSON {
                schemaVersion = 1;
                apps = {
                  common-app = {
                    version = "1.0.0";
                    url = "https://example.com/common.AppImage";
                    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
                  };
                  desktop-app = {
                    version = "2.0.0";
                    url = "https://example.com/desktop.AppImage";
                    hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
                    tags = [ "desktop" ];
                  };
                  excluded-app = {
                    version = "3.0.0";
                    url = "https://example.com/excluded.AppImage";
                    hash = "sha256-CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC=";
                  };
                };
              }
            );
            evaled = lib.evalModules {
              specialArgs = { inherit pkgs; };
              modules = [
                ./modules/home-manager.nix
                (
                  { lib, ... }:
                  {
                    options = {
                      home.packages = lib.mkOption {
                        type = lib.types.listOf lib.types.package;
                        default = [ ];
                      };
                      xdg.configFile = lib.mkOption {
                        type = lib.types.attrsOf (lib.types.attrsOf lib.types.anything);
                        default = { };
                      };
                      assertions = lib.mkOption {
                        type = lib.types.listOf lib.types.unspecified;
                        default = [ ];
                      };
                    };
                    config.programs.appinix = {
                      enable = true;
                      installCli = false;
                      manifestFile = sampleManifest;
                      manifestWritePath = "/tmp/appimages.json";
                      githubTokenFile = "/tmp/gh-token";
                      knownTags = [ "desktop" ];
                      tags = [ "common" ];
                      include = [ "desktop-app" ];
                      exclude = [ "excluded-app" ];
                      overrides.common-app = {
                        profile = "export FOO=1";
                        extraPkgs = p: [ p.hello ];
                      };
                      overrides.desktop-app.mode = "wrapper";
                      extraApps.manual-extra = {
                        version = "0.1.0";
                        url = "https://example.com/manual.AppImage";
                        hash = "sha256-DDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDD=";
                        mode = "wrapper";
                      };
                    };
                  }
                )
              ];
            };
            pkgNames = map (p: p.pname) evaled.config.home.packages;
            commonPkg = builtins.head (builtins.filter (p: p.pname == "common-app") evaled.config.home.packages);
            desktopPkg = builtins.head (builtins.filter (p: p.pname == "desktop-app") evaled.config.home.packages);
            wrapperPkg = builtins.head (builtins.filter (p: p.pname == "manual-extra") evaled.config.home.packages);
            expected = [
              "common-app"
              "desktop-app"
              "manual-extra"
            ];
            cliCfg = builtins.fromJSON evaled.config.xdg.configFile."appinix/config.json".text;
            failedAssertions = builtins.filter (a: !a.assertion) evaled.config.assertions;

            evaledDefaults = lib.evalModules {
              specialArgs = { inherit pkgs; };
              modules = [
                ./modules/home-manager.nix
                (
                  { lib, ... }:
                  {
                    options = {
                      home.packages = lib.mkOption {
                        type = lib.types.listOf lib.types.package;
                        default = [ ];
                      };
                      xdg.configFile = lib.mkOption {
                        type = lib.types.attrsOf (lib.types.attrsOf lib.types.anything);
                        default = { };
                      };
                      assertions = lib.mkOption {
                        type = lib.types.listOf lib.types.unspecified;
                        default = [ ];
                      };
                    };
                    config.programs.appinix = {
                      enable = true;
                      installCli = false;
                      manifestFile = sampleManifest;
                      tags = [ "common" ];
                      defaultExtraPkgs = [ pkgs.zlib ];
                      defaultProfile = "export GLOBAL_VAR=1";
                      overrides.common-app = {
                        profile = "export FOO=1";
                        extraPkgs = p: [ p.hello ];
                      };
                      extraApps.manual-extra = {
                        version = "0.1.0";
                        url = "https://example.com/manual.AppImage";
                        hash = "sha256-DDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDD=";
                        mode = "wrapper";
                        profile = "export APP_VAR=2";
                        extraPkgs = [ pkgs.icu ];
                      };
                    };
                  }
                )
              ];
            };
            defCommonPkg = builtins.head (builtins.filter (p: p.pname == "common-app") evaledDefaults.config.home.packages);
            defWrapperPkg = builtins.head (builtins.filter (p: p.pname == "manual-extra") evaledDefaults.config.home.packages);
            defCommonTargetPkgs = defCommonPkg.args.targetPkgs pkgs;
            defWrapperTargetPkgs = defWrapperPkg.args.targetPkgs pkgs;
          in
          assert lib.assertMsg (failedAssertions == [ ])
            "Assertions failed: ${builtins.toJSON failedAssertions}";
          assert lib.assertMsg (lib.hasInfix "unset QT_PLUGIN_PATH" commonPkg.args.profile)
            "compat mode should unset QT_PLUGIN_PATH";
          assert lib.assertMsg (lib.hasInfix "FONTCONFIG_FILE=/etc/fonts/fonts.conf" commonPkg.args.profile)
            "compat mode should set FONTCONFIG_FILE";
          assert lib.assertMsg (lib.hasInfix "export FOO=1" commonPkg.args.profile)
            "compat mode should preserve user profile";
          assert lib.assertMsg (wrapperPkg.args.profile == "" && desktopPkg.args.profile == "")
            "wrapper mode should keep raw profile";
          assert lib.assertMsg (
            lib.hasInfix "export GLOBAL_VAR=1" defCommonPkg.args.profile
            && lib.hasInfix "export FOO=1" defCommonPkg.args.profile
          ) "defaultProfile should merge with override profile in compat mode";
          assert lib.assertMsg (
            lib.hasInfix "export GLOBAL_VAR=1" defWrapperPkg.args.profile
            && lib.hasInfix "export APP_VAR=2" defWrapperPkg.args.profile
          ) "defaultProfile should merge with app profile in wrapper mode";
          assert lib.assertMsg (
            builtins.elem pkgs.zlib defCommonTargetPkgs
            && builtins.elem pkgs.hello defCommonTargetPkgs
          ) "defaultExtraPkgs should merge with override extraPkgs";
          assert lib.assertMsg (
            builtins.elem pkgs.zlib defWrapperTargetPkgs
            && builtins.elem pkgs.icu defWrapperTargetPkgs
          ) "defaultExtraPkgs should merge with extraApps extraPkgs";
          assert lib.assertMsg (cliCfg.knownTags == [ "common" "desktop" ])
            "knownTags mismatch in generated CLI config";
          assert lib.assertMsg (pkgNames == expected)
            "Unexpected selected packages: ${builtins.toJSON pkgNames}";
          assert lib.assertMsg (cliCfg.manifestPath == "/tmp/appimages.json")
            "manifestPath mismatch in generated CLI config";
          assert lib.assertMsg (cliCfg.githubTokenFile == "/tmp/gh-token")
            "githubTokenFile mismatch in generated CLI config";
          pkgs.runCommand "appinix-module-test" { } ''
            touch "$out"
          '';
      });
    };
}
