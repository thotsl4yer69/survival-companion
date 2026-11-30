#!/usr/bin/env bash
# Install a complete verified release. --stage DIR performs the same payload and
# service-file installation in an empty directory without touching the host.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX=""
STAGE_ONLY=0
if [[ ${1:-} == --stage && $# == 2 ]]; then
  mkdir -p -- "$2"
  PREFIX="$(cd "$2" && pwd -P)"
  [[ "$PREFIX" != / && -z "$(ls -A "$PREFIX")" ]] || { echo 'Stage directory must be empty and not /' >&2; exit 1; }
  STAGE_ONLY=1
elif [[ $# != 0 ]]; then
  echo 'Usage: install_jetson.sh [--stage EMPTY_DIRECTORY]' >&2; exit 2
elif [[ $EUID -ne 0 ]]; then
  echo 'Run using sudo: sudo bash deploy/install_jetson.sh' >&2; exit 1
fi
command -v python3 >/dev/null || { echo 'Python 3.9 or newer is required.' >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,9), "Python 3.9 or newer is required"'
install -d -m 0755 "$PREFIX/opt" "$PREFIX/etc/systemd/system"
install -d -m 0700 "$PREFIX/etc/blackbox" "$PREFIX/var/lib/blackbox/runtime"
TEMP="$(mktemp -d "$PREFIX/opt/.blackbox-stage-XXXXXXXX")"
trap '[[ -d "$TEMP" ]] && rm -rf -- "$TEMP"' EXIT
python3 "$ROOT/tools/stage_release.py" "$TEMP"
if [[ -e "$PREFIX/opt/blackbox" ]]; then
  BACKUP="$PREFIX/opt/blackbox.previous.$(date -u +%Y%m%dT%H%M%SZ).$$"
  mv -- "$PREFIX/opt/blackbox" "$BACKUP"
  echo "Previous installation retained at $BACKUP"
fi
mv -- "$TEMP" "$PREFIX/opt/blackbox"
trap - EXIT
if [[ ! -f "$PREFIX/etc/blackbox/blackbox.env" ]]; then
  install -m 0600 "$ROOT/deploy/blackbox.env.example" "$PREFIX/etc/blackbox/blackbox.env"
fi
install -m 0644 "$ROOT/deploy/blackbox.service" "$PREFIX/etc/systemd/system/blackbox.service"
install -m 0644 "$ROOT/deploy/blackbox-library.service" "$PREFIX/etc/systemd/system/blackbox-library.service"
if (( STAGE_ONLY )); then
  echo "Staged complete release in $PREFIX/opt/blackbox (no host services started)."
  exit 0
fi
id blackbox &>/dev/null || useradd --system --create-home --home-dir /var/lib/blackbox --shell /usr/sbin/nologin blackbox
chown -R blackbox:blackbox /var/lib/blackbox
for group in video render plugdev; do getent group "$group" >/dev/null && usermod -aG "$group" blackbox; done
# Receiver (RTL-SDR, receive only): the tools from the distribution, and the dongle kept off the TV-tuner driver.
if command -v apt-get >/dev/null; then
  apt-get install -y --no-install-recommends rtl-sdr rtl-433 \
    || echo 'rtl-sdr/rtl-433 not installed (offline?): the Receiver page will say what is missing.'
fi
install -m 0644 "$ROOT/deploy/blacklist-rtlsdr.conf" /etc/modprobe.d/blacklist-rtlsdr.conf
modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
systemctl daemon-reload
systemctl enable blackbox.service
if grep -Eq '^BLACKBOX_VAULT=.+' /etc/blackbox/blackbox.env; then
  systemctl enable blackbox-library.service
  systemctl restart blackbox-library.service
else
  echo 'Set BLACKBOX_VAULT in /etc/blackbox/blackbox.env, then: sudo systemctl enable --now blackbox-library.service'
fi
systemctl restart blackbox.service
systemctl --no-pager status blackbox.service
echo 'BLACKBOX installed on loopback (http://127.0.0.1:8765) unless explicitly configured otherwise.'
