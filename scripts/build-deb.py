#!/usr/bin/env python3
"""Build a .deb with hash-locked, private Python dependencies (no install-time pip)."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def build(version, arch, output):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[+~][A-Za-z0-9.+~]+)?", version):
        raise ValueError("version must be a Debian-compatible version, e.g. 1.0.4")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp) / "root"
        app = stage / "usr/lib/geoip-router"
        app.mkdir(parents=True)
        lock = json.loads((ROOT / "Pipfile.lock").read_text())
        requirements = Path(temp) / "requirements.txt"
        requirements.write_text("\n".join(
            name + entry["version"] + " " + " ".join("--hash=" + h for h in entry["hashes"])
            for name, entry in sorted(lock["default"].items())
        ) + "\n")
        subprocess.run([
            sys.executable, "-m", "pip", "install", "--require-hashes", "--only-binary=:all:",
            "--platform", "any", "--implementation", "py", "--abi", "none", "--python-version", "3.12",
            "--no-compile", "--target", str(app / "vendor"), "-r", str(requirements),
        ], check=True)
        shutil.copy2(ROOT / "geoip_router.py", app)
        (app / "VERSION").write_text(version + "\n")
        for source, target in [
            ("launcher", "usr/bin/geoip-router"),
            ("geoip-router.service", "usr/lib/systemd/system/geoip-router.service"),
            ("geoip-router.conf", "etc/geoip-router"),
        ]:
            path = stage / target
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "packaging" / source, path)
            path.chmod(0o755 if source == "launcher" else 0o644)
        control = stage / "DEBIAN"
        control.mkdir()
        size = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) // 1024 + 1
        (control / "control").write_text(
            f"Package: geoip-router\nVersion: {version}\nArchitecture: {arch}\n"
            "Maintainer: GeoIP Router contributors <arashghamkhari@users.noreply.github.com>\n"
            "Section: net\nPriority: optional\n"
            "Depends: python3 (>= 3.12), init-system-helpers (>= 1.54), ca-certificates\n"
            f"Installed-Size: {size}\n"
            "Homepage: https://github.com/arashghamkhari/geoip-router\n"
            "Description: Country-based Linux routing daemon\n"
            " Routes country CIDRs using private, bundled Python dependencies.\n"
        )
        (control / "conffiles").write_text("/etc/geoip-router\n")
        for name in ("preinst", "postinst", "prerm", "postrm"):
            shutil.copy2(ROOT / "packaging" / name, control / name)
            (control / name).chmod(0o755)
        docs = stage / "usr/share/doc/geoip-router"
        docs.mkdir(parents=True)
        shutil.copy2(ROOT / "README.md", docs)
        shutil.copy2(requirements, docs / "bundled-requirements.txt")
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(stage),
                        str(output / f"geoip-router_{version}_{arch}.deb")], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--arch", choices=("amd64", "arm64"), required=True)
    parser.add_argument("--output", default="dist")
    args = parser.parse_args()
    build(args.version, args.arch, args.output)
