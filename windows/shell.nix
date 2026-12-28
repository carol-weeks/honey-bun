# Tools to build the Windows version on Linux.
{ pkgs ? import <nixpkgs> { } }:
pkgs.mkShell {
  packages = [ pkgs.curl pkgs.unzip pkgs.zip pkgs.nsis pkgs.imagemagick
               pkgs.pkgsCross.mingwW64.buildPackages.gcc ];
}
