# What scripts/deploy.sh ships to the NAS. scripts/deployed-commit.sh needs
# the same list.
DEPLOYED=(homeassistant esphome backup immich files assistant mdns camera-cloud
  heat-pump-gate firewall deployer agent dnsmasq caddy frigate voice compose.yaml
  # Only an export of the UI-edited main dashboard (scripts/dashboard.sh). HA
  # doesn't read it, so it would only cause restarts.
  ':!homeassistant/dashboards/home.yaml')
