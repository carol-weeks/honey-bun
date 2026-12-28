# NixOS service for the Sona Share server.
# Sona Share. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0.
{ config, lib, pkgs, ... }:
let cfg = config.services.sona-share;
in {
  options.services.sona-share = {
    enable = lib.mkEnableOption "the Sona Share server";
    package = lib.mkOption {
      type = lib.types.package;
      description = "The Sona Share package (default.nix in its repository).";
    };
    port = lib.mkOption { type = lib.types.port; default = 8490; };
    domain = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "share.sonalinux.com";
      description = "If set, nginx serves Sona Share here with HTTPS (Let's Encrypt).";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.sona-share = {
      description = "Sona Share server";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/sona-share-server --host 127.0.0.1 "
          + "--port ${toString cfg.port} --data /var/lib/sona-share --behind-proxy --quiet";
        DynamicUser = true;
        StateDirectory = "sona-share";
        Restart = "on-failure";
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
      };
    };

    services.nginx = lib.mkIf (cfg.domain != null) {
      enable = true;
      recommendedProxySettings = true;
      recommendedTlsSettings = true;
      virtualHosts.${cfg.domain} = {
        enableACME = true;
        forceSSL = true;
        locations."/" = {
          proxyPass = "http://127.0.0.1:${toString cfg.port}";
          extraConfig = ''
            client_max_body_size 20g;
            proxy_request_buffering off;
            proxy_buffering off;
            proxy_read_timeout 600s;
            proxy_send_timeout 600s;
          '';
        };
      };
    };
  };
}
