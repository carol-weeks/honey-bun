# Sona Share: the app and the server.
# Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
{ pkgs ? import <nixpkgs> { } }:
let py = pkgs.python3.withPackages (p: [ p.wxpython p.pygobject3 ]);
in pkgs.stdenv.mkDerivation {
  pname = "sona-share";
  version = "1.0.0";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./sona_share ./data ./tests ./LICENSE ./README.md ];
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
    lib=$out/lib/sona-share
    mkdir -p $lib $out/bin
    cp -r sona_share data $lib/
    find $lib -name __pycache__ -prune -exec rm -r {} +
    install -Dm644 data/sona-share.desktop $out/share/applications/sona-share.desktop
    install -Dm644 LICENSE $out/share/doc/sona-share/LICENSE
    makeWrapper ${py}/bin/python3 $out/bin/sona-share-server \
      --add-flags $lib/sona_share/server.py
  '';
  dontWrapGApps = true;
  postFixup = ''
    makeWrapper ${py}/bin/python3 $out/bin/sona-share \
      --add-flags $out/lib/sona-share/sona_share/__main__.py \
      --set SONA_SHARE_COMMAND $out/bin/sona-share \
      "''${gappsWrapperArgs[@]}" \
      --suffix PATH : ${pkgs.lib.makeBinPath [ pkgs.speechd pkgs.pipewire pkgs.xdg-utils ]}
  '';
  meta = {
    description = "Shared folders for Sona people, made for screen readers";
    homepage = "https://github.com/sona-groop/sona-share";
    license = pkgs.lib.licenses.agpl3Plus;
    mainProgram = "sona-share";
  };
}
