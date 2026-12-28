# Running a Family Sharing server on the internet

You need a computer that is always on, a name such as share.sonalinux.com that points to it, and enough disk space. Each new person gets 10 GB unless you change that.

## On NixOS

    { pkgs, ... }:
    let family-sharing = import (builtins.fetchTarball "https://github.com/sona-groop/family-sharing/archive/main.tar.gz") { inherit pkgs; };
    in {
      imports = [ ./nixos-module.nix ];          # from this repository
      services.family-sharing = {
        enable = true;
        package = family-sharing;
        domain = "share.sonalinux.com";
      };
      security.acme.acceptTerms = true;
      security.acme.defaults.email = "you@example.org";
      networking.firewall.allowedTCPPorts = [ 80 443 ];
    }

This also sets up nginx with https, which the app insists on for internet addresses.

## The first account

Read the setup code on the server: `sudo cat /var/lib/private/family-sharing/setup-code.txt`. In the app choose "Join with an invitation" and type a link made of the address, `/i/` and that code, such as `https://share.sonalinux.com/i/abcd-abcd-abcd-abcd`. This first person is the administrator, who invites the others by email.

Then choose Email and sign up settings of the server in the Account menu, so that the server can send the invitations by itself. The password of the email account is kept in `settings.json` in the data folder, which only the server can read.

## Good to know

- Everything is in one folder, /var/lib/family-sharing: `family-sharing.db`, `settings.json` and `blobs`. Back up both together, with the server stopped.
- `family-sharing-server --help` lists the settings: space for each person, the biggest file, and how much of the disk always stays free.
- `--behind-proxy` may only be used when a web server such as nginx is in front, because it believes the address that one passes on.
- Whoever runs the server can read the files. Tell people so.
