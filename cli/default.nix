{
  lib,
  python3Packages,
  nix,
}:
python3Packages.buildPythonApplication {
  pname = "nix-appimage-helper";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [
    python3Packages.setuptools
  ];

  makeWrapperArgs = [
    "--suffix"
    "PATH"
    ":"
    (lib.makeBinPath [ nix ])
  ];

  meta = {
    description = "CLI helper for managing declarative AppImage manifests in Nix";
    mainProgram = "nix-appimage-helper";
  };
}
