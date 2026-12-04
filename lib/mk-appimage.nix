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
    profile
    ;
  src = resolvedSrc;
  extraPkgs =
    if builtins.isFunction extraPkgs then extraPkgs else (_: extraPkgs);

  extraInstallCommands = ''
    ${extractDesktopCmd} --out "$out"
    ${extraInstallCommands}
  '';
}
