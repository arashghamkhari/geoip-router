#!/usr/bin/env bash
set -euo pipefail

APP_NAME="geoip-router"
APP_DIR="/opt/${APP_NAME}"
VENV_DIR="${APP_DIR}/.venv"
RELEASE_API="https://api.github.com/repos/arashghamkhari/geoip-router/releases/latest"
SERVICE_FILE="/etc/systemd/system/${APP_NAME}.service"
CONFIG_FILE="/etc/geoip-router"

require_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    echo "This installer must run as root." >&2
    exit 1
  fi
}

detect_pkg_manager() {
  if command -v apt-get >/dev/null 2>&1; then
    echo "apt"
    return
  fi
  if command -v dnf >/dev/null 2>&1; then
    echo "dnf"
    return
  fi
  if command -v yum >/dev/null 2>&1; then
    echo "yum"
    return
  fi
  if command -v pacman >/dev/null 2>&1; then
    echo "pacman"
    return
  fi
  echo "unsupported"
}

install_packages() {
  local pm
  pm="$(detect_pkg_manager)"

  case "${pm}" in
    apt)
      export DEBIAN_FRONTEND=noninteractive
      apt-get update
      apt-get install -y python3 python3-pip python3-venv curl ca-certificates unzip
      ;;
    dnf)
      dnf install -y python3 python3-pip python3-venv curl ca-certificates unzip
      ;;
    yum)
      yum install -y python3 python3-pip python3-venv curl ca-certificates unzip
      ;;
    pacman)
      pacman -Sy --noconfirm python python-pip curl ca-certificates unzip
      ;;
    *)
      echo "Unsupported package manager. Please install python3, pip, venv, curl, ca-certificates, and unzip manually." >&2
      exit 1
      ;;
  esac
}

get_latest_release_tarball_url() {
  local release_json tarball_url

  release_json="$(curl -fsSL "${RELEASE_API}")"
  tarball_url="$(printf '%s' "${release_json}" | grep -o '"tarball_url"[[:space:]]*:[[:space:]]*"[^"]*' | sed 's/"tarball_url"[[:space:]]*:[[:space:]]*"//')"

  if [[ -z "${tarball_url}" ]]; then
    echo "Unable to determine latest release tarball URL" >&2
    exit 1
  fi

  printf '%s' "${tarball_url}"
}

install_app_files() {
  local target="$1" tmpdir release_archive extracted_dir tarball_url
  tarball_url="$(get_latest_release_tarball_url)"
  tmpdir="$(mktemp -d)"
  release_archive="${tmpdir}/release.tar.gz"
  if ! curl -fsSL "${tarball_url}" -o "${release_archive}" ||
     ! tar -xzf "${release_archive}" -C "${tmpdir}"; then
    rm -rf "${tmpdir}"
    return 1
  fi
  extracted_dir="$(find "${tmpdir}" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  if [[ -z "${extracted_dir}" || ! -f "${extracted_dir}/geoip_router.py" || ! -f "${extracted_dir}/Pipfile" ]]; then
    echo "Release archive is missing required application files" >&2
    rm -rf "${tmpdir}"
    return 1
  fi
  if ! cp -a "${extracted_dir}/." "${target}/" || ! chmod 0755 "${target}/geoip_router.py"; then
    rm -rf "${tmpdir}"
    return 1
  fi
  rm -rf "${tmpdir}"
}

install_python_deps() {
  local target="$1"
  python3 -m venv "${target}/.venv" || return 1
  "${target}/.venv/bin/pip" install --upgrade pip pipenv || return 1
  (cd "${target}" && PIPENV_VENV_IN_PROJECT=1 "${target}/.venv/bin/pipenv" install requests pyroute2) || return 1
  "${target}/.venv/bin/python" -c 'import requests, pyroute2' || return 1
}

# Keep the old tree and unit until the new service has started successfully.
install_transaction() (
  local stage backup unit_backup had_app=0 had_unit=0 was_active=0 activated=0 new_installed=0
  stage="$(mktemp -d "${APP_DIR}.stage.XXXXXX")"
  backup="${stage}.backup"
  unit_backup="${stage}.service"
  rollback() {
    local status=$?
    trap - EXIT
    if (( status != 0 && activated )); then
      systemctl stop "${APP_NAME}.service" || true
      if (( new_installed )); then rm -rf "${APP_DIR}"; fi
      if (( had_app )); then mv "${backup}" "${APP_DIR}" || true; fi
      if (( had_unit )); then cp -a "${unit_backup}" "${SERVICE_FILE}" || true; else rm -f "${SERVICE_FILE}"; fi
      systemctl daemon-reload || true
      if (( was_active )); then systemctl start "${APP_NAME}.service" || true; fi
    fi
    rm -rf "${stage}"
    rm -f "${unit_backup}"
    exit "$status"
  }
  trap rollback EXIT
  install_app_files "${stage}"
  install_python_deps "${stage}"
  install_config
  if [[ -e "${SERVICE_FILE}" ]]; then cp -a "${SERVICE_FILE}" "${unit_backup}"; had_unit=1; fi
  activated=1
  if systemctl is-active --quiet "${APP_NAME}.service"; then
    was_active=1
    systemctl stop "${APP_NAME}.service"
  fi
  if [[ -e "${APP_DIR}" ]]; then mv "${APP_DIR}" "${backup}"; had_app=1; fi
  mv "${stage}" "${APP_DIR}"
  new_installed=1
  install_service
  systemctl is-active --quiet "${APP_NAME}.service"
  rm -rf "${backup}"
  activated=0
)

install_config() {
  if [[ ! -f "${CONFIG_FILE}" ]]; then
    cat > "${CONFIG_FILE}" <<'CFGEOF'
# COUNTRY=interface:gateway
# Example:
# IR=eth0:192.168.1.1
# FR=eth1:10.10.10.1
# DE=eth2

CFGEOF
    chmod 0644 "${CONFIG_FILE}"
  fi
}

install_service() {
  cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=GeoIP Router
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/.venv/bin/python ${APP_DIR}/geoip_router.py
Restart=always
RestartSec=5
User=root
Group=root

[Install]
WantedBy=multi-user.target
EOF

  chmod 0644 "${SERVICE_FILE}"
  systemctl daemon-reload
  systemctl enable --now "${APP_NAME}.service"
}

show_status() {
  echo
  echo "Installed successfully."
  echo "Config file: ${CONFIG_FILE}"
  echo "Service file: ${SERVICE_FILE}"
  echo
  systemctl --no-pager --full status "${APP_NAME}.service" || true
}

main() {
  require_root
  install_packages
  install_transaction
  show_status
}

main "$@"
