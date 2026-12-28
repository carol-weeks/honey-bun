# NixOS service for the Honey Bun server.
# Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0.
{ config, lib, pkgs, ... }:
let cfg = config.services.honey-bun;
in {
  options.services.honey-bun = {
    enable = lib.mkEnableOption "the Honey Bun server";
    package = lib.mkOption {
      type = lib.types.package;
      description = "The Honey Bun package (default.nix in its repository).";
    };
    port = lib.mkOption { type = lib.types.port; default = 8490; };
    domain = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "share.sonalinux.com";
      description = "If set, nginx serves Honey Bun here with HTTPS (Let's Encrypt).";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.honey-bun = {
      description = "Honey Bun server";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/honey-bun-server --host 127.0.0.1 "
          + "--port ${toString cfg.port} --data /var/lib/honey-bun --behind-proxy --quiet";
        DynamicUser = true;
        StateDirectory = "honey-bun";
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
