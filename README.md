# Geoip Router

A lightweight daemon that routes traffic per-country using GeoIP CIDR data from IP2Location and the Linux routing table.

## Features

- Automatically downloads the latest IP2Location CIDR dataset.
- Summarizes IP ranges per country.
- Applies per-country routes defined.
- Cleans up routes on shutdown and supports optional purge of configuration via uninstall.

## Prerequisites

- Linux system with `systemd`, iptables/iproute2, and root privileges.
- Python 3.8+ with `requests` and `pyroute2`.

## Installation

```bash
curl -LsSf https://raw.githubusercontent.com/arashghamkhari/geoip-router/refs/heads/main/install.sh | sh
```

After installation the service is enabled and started automatically.

## Configuration

Edit `/etc/geoip-router` to map country codes to network interfaces and optional gateways:

```
# COUNTRY=interface[:gateway]
IR=eth0:192.168.1.1
FR=eth5:10.10.10.1
DE=eth2
```

Reload or restart the `geoip-router` service after changes:
```bash
systemctl restart geoip-router.service
```

## Uninstallation

To remove the application while keeping your configuration:
```bash
bash uninstall.sh
```

To remove everything, including `/etc/geoip-router`:
```bash
bash uninstall.sh --purge
```

If route cleanup fails on shutdown, rerun `bash uninstall.sh` after ensuring `pyroute2` is available.
## Route ownership and conflicts

GeoIP Router marks routes in the main routing table with Linux route protocol
`253`. Reserve this protocol number for GeoIP Router on the host: another
application using the same number may have its routes mistaken for GeoIP
Router routes. On restart, marked routes are recovered from the kernel and
reconciled with the current configuration. Routes from older versions that
lack this marker cannot be identified safely and must be inspected manually.

If another route already occupies a desired destination in the main table,
the daemon leaves it in place and logs a conflict. It retries on later checks.
The installer stages dependencies before replacing an installation and rolls
back if the service fails its initial systemd active-state check. That check
does not verify that GeoIP data was downloaded or that all routes were applied.
