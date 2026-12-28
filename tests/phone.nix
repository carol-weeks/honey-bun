# For tests/phone_test.sh: Chromium and WebKit (the engine of Safari).
{ pkgs ? import <nixpkgs> { } }:
pkgs.mkShell {
  packages = [ (pkgs.python3.withPackages (p: [ p.playwright p.pyflakes ])) ];
  PLAYWRIGHT_BROWSERS_PATH = pkgs.playwright-driver.browsers.override {
    withFirefox = false; withFfmpeg = false; withChromium = false; };
  PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS = "true";
}
