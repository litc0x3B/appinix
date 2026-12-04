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

  extractCmd = lib.escapeShellArgs [
    (lib.getExe pkgs.python3)
    ./extract_appimage.py
    "--src"
    "${resolvedSrc}"
    "--appimage-exec"
    "${pkgs.appimageTools.appimage-exec}/bin/appimage-exec.sh"
    "--dwarfsextract"
    "${pkgs.dwarfs}/bin/dwarfsextract"
  ];

  contents =
    pkgs.runCommand "${pname}-${version}-extracted"
      {
        strictDeps = true;
      }
      ''
        ${extractCmd} --out "$out"
      '';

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
      "${icon}"
    ]
  );

  stubDefsScript = pkgs.writeText "appinix-stub-defs.py" ''
    import json
    import sys

    names = ["BWRAP_PATH", "APPRUN_PATH", "CONTENTS_DIR", "SELF_APPIMAGE"]
    for macro, val in zip(names, sys.argv[1:]):
        print(f"#define {macro} {json.dumps(val, ensure_ascii=False)}")
  '';

  compatStubCmd = lib.optionalString (mode == "compat") ''
    stubDir="$out/libexec"
    stubName=${lib.escapeShellArg "${pname}.AppImage"}
    stubPath="$stubDir/$stubName"
    binPath="$out/bin/${lib.escapeShellArg pname}"
    bwrapBin="$(readlink -f "$binPath")"
    stubDefs="$TMPDIR/appinix-stub-defs.h"

    mkdir -p "$stubDir"
    ${lib.getExe pkgs.python3} ${stubDefsScript} \
      "$bwrapBin" \
      ${lib.escapeShellArg "${contents}/AppRun"} \
      ${lib.escapeShellArg "${contents}"} \
      "$stubPath" > "$stubDefs"
    ${lib.escapeShellArg "${pkgs.stdenv.cc}/bin/cc"} -O2 -s -include "$stubDefs" -o "$stubPath" ${./appimage_stub.c}
    rm -f "$stubDefs"
    ln -sf "../libexec/$stubName" "$binPath"
  '';
in
pkgs.appimageTools.wrapAppImage {
  inherit
    pname
    version
    contents
    ;
  profile = effectiveProfile;
  extraPkgs =
    if builtins.isFunction extraPkgs then extraPkgs else (_: extraPkgs);

  extraInstallCommands = ''
    ${extractDesktopCmd} --out "$out"
    ${compatStubCmd}
    ${extraInstallCommands}
  '';
}
