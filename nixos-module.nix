# NixOS service for the Family Sharing server.
# Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0.
{ config, lib, pkgs, ... }:
let cfg = config.services.family-sharing;
in {
  options.services.family-sharing = {
    enable = lib.mkEnableOption "the Family Sharing server";
    package = lib.mkOption {
      type = lib.types.package;
      description = "The Family Sharing package (default.nix in its repository).";
    };
    port = lib.mkOption { type = lib.types.port; default = 8490; };
    domain = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "share.sonalinux.com";
      description = "If set, nginx serves Family Sharing here with HTTPS (Let's Encrypt).";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.family-sharing = {
      description = "Family Sharing server";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/family-sharing-server --host 127.0.0.1 "
          + "--port ${toString cfg.port} --data /var/lib/family-sharing --behind-proxy --quiet";
        DynamicUser = true;
        StateDirectory = "family-sharing";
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
