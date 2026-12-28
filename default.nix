# Family Sharing: the app and the server.
# Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
{ pkgs ? import <nixpkgs> { } }:
let py = pkgs.python3.withPackages (p: [ p.wxpython p.pygobject3 ]);
in pkgs.stdenv.mkDerivation {
  pname = "family-sharing";
  version = "1.2.0";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./family_sharing ./data ./tests ./LICENSE ./README.md ];
  };
  nativeBuildInputs = [ pkgs.wrapGAppsHook3 pkgs.gobject-introspection ];
  buildInputs = [ pkgs.gtk3 py ];
  dontBuild = true;
  doCheck = true;
  checkPhase = ''
    patchShebangs tests
    PATH=${py}/bin:$PATH tests/run.sh
  '';
  installPhase = ''
    lib=$out/lib/family-sharing
    mkdir -p $lib $out/bin
    cp -r family_sharing data $lib/
    find $lib -name __pycache__ -prune -exec rm -r {} +
    install -Dm644 data/family-sharing.desktop $out/share/applications/family-sharing.desktop
    install -Dm644 LICENSE $out/share/doc/family-sharing/LICENSE
    makeWrapper ${py}/bin/python3 $out/bin/family-sharing-server \
      --add-flags $lib/family_sharing/server.py
  '';
  dontWrapGApps = true;
  postFixup = ''
    makeWrapper ${py}/bin/python3 $out/bin/family-sharing \
      --add-flags $out/lib/family-sharing/family_sharing/__main__.py \
      --set FAMILY_SHARING_COMMAND $out/bin/family-sharing \
      "''${gappsWrapperArgs[@]}" \
      --suffix PATH : ${pkgs.lib.makeBinPath [ pkgs.speechd pkgs.pipewire pkgs.xdg-utils ]}
  '';
  meta = {
    description = "Shared folders for Sona people, made for screen readers";
    homepage = "https://github.com/sona-groop/family-sharing";
    license = pkgs.lib.licenses.agpl3Plus;
    mainProgram = "family-sharing";
  };
}
