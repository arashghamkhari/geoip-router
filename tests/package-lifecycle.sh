#!/bin/bash
# Runs only on an expendable VM/container. Installs and removes real packages.
set -euo pipefail
previous=$(realpath "$1")
current=$(realpath "$2")
export DEBIAN_FRONTEND=noninteractive
apt-get install -y "$previous"
geoip-router --version
if geoip-router --check-config; then
    echo "Empty configuration unexpectedly validated" >&2
    exit 1
fi
# The initial template must not start a daemon without configured routes.
if [ -d /run/systemd/system ]; then
    ! systemctl is-active --quiet geoip-router.service
    systemctl disable geoip-router.service
fi
printf '\n# Local configuration must survive upgrades.\n' >> /etc/geoip-router
cp /etc/geoip-router /tmp/geoip-router-test-config
mkdir -p /var/lib/geoip-router
printf 'keep\n' > /var/lib/geoip-router/package-test
apt-get install -y "$current"
cmp /etc/geoip-router /tmp/geoip-router-test-config
test -f /var/lib/geoip-router/package-test
if [ -d /run/systemd/system ]; then
    ! systemctl is-enabled --quiet geoip-router.service
fi
apt-get remove -y geoip-router
test -f /etc/geoip-router
test -f /var/lib/geoip-router/package-test
apt-get purge -y geoip-router
test ! -e /etc/geoip-router
test ! -e /var/lib/geoip-router
test ! -e /usr/bin/geoip-router
test ! -e /usr/lib/geoip-router
