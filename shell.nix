# Everything to work on Family Sharing and test it on a hidden screen.
{ pkgs ? import <nixpkgs> { } }:
pkgs.mkShell {
  packages = [
    (pkgs.python3.withPackages (p: [ p.wxpython p.pygobject3 p.pyatspi p.pyflakes ]))
    pkgs.gobject-introspection pkgs.gtk3 pkgs.at-spi2-core pkgs.xorg-server pkgs.dbus
    pkgs.xdotool pkgs.metacity pkgs.imagemagick pkgs.wineWow64Packages.stable
  ];
  # So that a private D-Bus session finds its own accessibility bus.
  shellHook = "export XDG_DATA_DIRS=${pkgs.at-spi2-core}/share:$XDG_DATA_DIRS";
}
