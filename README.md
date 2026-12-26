# GeoIP Router

A Linux daemon that downloads IP2Location country CIDRs and applies country-based
routes. Install and remove it using Debian packages; no installer script or
install-time Python downloads are required.

## Supported systems

Packages are built for `amd64` and `arm64`. They require system Python 3.12 or
newer, CA certificates, and systemd for service operation. Ubuntu 24.04 is the
initial CI platform. Debian releases with Python 3.12+ can satisfy the runtime
requirements but are not yet part of the CI matrix. Debian 12 and Ubuntu 22.04
with their default Python versions are not supported.

Dependencies are private to the application, bundled from `Pipfile.lock` using
hash-verified pure Python wheels. System Python is not bundled or modified.

## Installation and upgrades

Download the package matching `dpkg --print-architecture` from
[GitHub Releases](https://github.com/arashghamkhari/geoip-router/releases).
From the directory containing the downloaded file:

```bash
sudo apt install ./geoip-router-1.0.4-amd64.deb
# On ARM64, use geoip-router-1.0.4-arm64.deb instead.
```

The filenames above illustrate version 1.0.4; use the version you downloaded.
Install a newer package with the same command to upgrade. APT manages installed
files and dependencies. `/etc/geoip-router` is a dpkg conffile: local changes are
preserved, and dpkg may ask how to handle a changed upstream configuration.
Package upgrades use normal dpkg behavior; they do not provide automatic rollback.

The service is enabled on first installation. The initial configuration contains
only comments, so systemd skips starting the daemon until mappings are configured:

```text
# COUNTRY=interface[:gateway]
IR=eth0:192.168.1.1
FR=eth5:10.10.10.1
DE=eth2
```

Edit `/etc/geoip-router`, then validate and start:

```bash
sudo geoip-router --check-config
sudo systemctl start geoip-router.service
```

After later configuration changes, use `sudo systemctl restart geoip-router.service`.
Inspect status with `systemctl status geoip-router.service` and logs with
`journalctl -u geoip-router.service`. Administratively disabled services remain
disabled during package upgrades. Startup and stop actions honor `policy-rc.d`.

## Removal

```bash
sudo apt remove geoip-router  # retains configuration and downloaded data
sudo apt purge geoip-router  # also removes configuration and downloaded data
```

On systems running systemd, removal stops the service and removes its marked
routes before deleting the program. Failed route cleanup aborts removal so it
can be retried. Do not remove installed files manually.

## Migrating an installation made by the old scripts

The old service in `/etc/systemd/system` would override the packaged service.
The package refuses a first installation while that legacy unit remains.
Preserve `/etc/geoip-router` and stop the old service before installing:

```bash
sudo systemctl disable --now geoip-router.service
sudo mv /etc/systemd/system/geoip-router.service /root/geoip-router.service.legacy
sudo systemctl daemon-reload
sudo apt install ./geoip-router-1.0.4-amd64.deb
```

The old `/opt/geoip-router` tree is not deleted automatically. It can be removed
after the packaged service works. Do not run the old uninstaller afterward: it
would delete configuration or state used by the package.

## Route ownership

The daemon marks its routes in the main routing table with Linux route protocol
`253`. Reserve this number for GeoIP Router on the host. On restart, marked routes
are recovered from the kernel and reconciled with current configuration. Routes
from older versions without the marker cannot be identified safely and require
manual inspection.

If another route occupies the desired destination, the daemon leaves it in place,
logs a conflict, and retries on later checks. Routes in other tables are preserved.

## Builds and releases

`.github/workflows/deb.yml` builds and tests packages natively on Ubuntu 24.04
for both architectures. Pull requests and pushes to `main` produce downloadable
workflow artifacts with a development version derived from the latest version tag.
Manual runs require an explicit package version and also publish a release; there
is no default release version. If its tag does not exist, it is created at the
commit used for the build. An existing tag must point to that same commit.
Pushing a new `vX.Y.Z` tag builds both packages, runs tests, and then creates or
updates the GitHub Release with `.deb` files and SHA-256 checksums.
Workflow artifacts are also uploaded as individual, unzipped files named
`geoip-router-VERSION-ARCH.deb` and `geoip-router-VERSION-ARCH.deb.sha256`. Both architecture
jobs must succeed before publishing. Adding this workflow does not rebuild old tags.

Local build (requires Python with pip and `dpkg-deb`):

```bash
python3 scripts/build-deb.py --version 1.0.4 --arch amd64
```

Run unit tests using an environment containing the locked dependencies:

```bash
python3 -B -m unittest discover -s tests -v
```

CI also tests real kernel routes in a fresh network namespace and package install,
upgrade, remove, and purge on disposable runners. `tests/package-lifecycle.sh`
modifies the system and must only be run in an expendable VM or container.
