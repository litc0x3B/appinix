{
  pkgs,
  lib ? pkgs.lib,
}:
{
  pname,
  version ? "latest",
  url ? null,
  hash ? null,
  src ? null,
  mode ? "compat",
  extraPkgs ? (_: [ ]),
  profile ? "",
  desktopFile ? null,
  icon ? null,
  extraInstallCommands ? "",
  ...
}:
let
  resolvedSrc =
    if src != null then
      src
    else
      assert lib.assertMsg (url != null && hash != null)
        "mkAppImage (${pname}): either 'src' or both 'url' and 'hash' must be provided.";
      pkgs.fetchurl {
        inherit url hash;
      };

  compatProfile = ''
    if [ -z "''${APPIMAGE:-}" ]; then
      export APPIMAGE="${resolvedSrc}"
    fi
    if [ -z "''${FONTCONFIG_FILE:-}" ] && [ -e /etc/fonts/fonts.conf ]; then
      export FONTCONFIG_FILE=/etc/fonts/fonts.conf
    fi
    unset QT_PLUGIN_PATH
  '';

  effectiveProfile =
    assert lib.assertMsg (builtins.elem mode [ "compat" "wrapper" ])
      "mkAppImage (${pname}): invalid mode '${mode}' (expected 'compat' or 'wrapper').";
    if mode == "compat" then
      compatProfile + lib.optionalString (profile != "") ("\n" + profile)
    else
      profile;

  contents = pkgs.appimageTools.extract {
    inherit pname version;
    src = resolvedSrc;
  };

  extractDesktopCmd = lib.escapeShellArgs (
    [
      (lib.getExe pkgs.python3)
      ./desktop_extract.py
      "--contents"
      (toString contents)
      "--pname"
      pname
    ]
    ++ lib.optionals (desktopFile != null) [
      "--desktop-file"
      desktopFile
    ]
    ++ lib.optionals (icon != null) [
      "--icon"
      (toString icon)
    ]
  );
in
pkgs.appimageTools.wrapType2 {
  inherit
    pname
    version
    ;
  profile = effectiveProfile;
  src = resolvedSrc;
  extraPkgs =
    if builtins.isFunction extraPkgs then extraPkgs else (_: extraPkgs);

  extraInstallCommands = ''
    ${extractDesktopCmd} --out "$out"
    ${extraInstallCommands}
  '';
}
