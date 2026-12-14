#!/usr/bin/env bash
# Install BLACKBOX on a Jetson Orin that runs Sentient Core (sc-llm on 127.0.0.1:18080), everything on the NVMe:
#   /mnt/orin-ai/blackbox/app     verified release (previous one kept as app.previous)
#   /mnt/orin-ai/blackbox/vault   the Vault (fill it with vault_pull.py and copies from the PC)
#   /mnt/orin-ai/blackbox/state   database, logs, kiwix runtime (the only place the services may write)
# Run from a checkout of projects/blackbox-ghostlink:  sudo bash deploy/orin-sc/install.sh
# Touches nothing of Sentient Core's; installs no packages; starts no model.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/deploy/orin-sc"
BASE=/mnt/orin-ai/blackbox
die() { echo "install: $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || die "run with sudo"
mountpoint -q /mnt/orin-ai || die "/mnt/orin-ai (NVMe) is not mounted"
python3 -c 'import sys; assert sys.version_info >= (3, 9)' || die "Python 3.9 or newer is required"

id blackbox &>/dev/null || useradd --system --no-create-home --home-dir "$BASE/state" --shell /usr/sbin/nologin blackbox
install -d -m 0755 "$BASE" "$BASE/vault"
install -d -m 0700 -o blackbox -g blackbox "$BASE/state" "$BASE/state/runtime"

STAGE="$(mktemp -d "$BASE/.stage-XXXXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
python3 "$ROOT/tools/stage_release.py" "$STAGE/app"
chmod -R a+rX,go-w "$STAGE/app"
if [[ -e "$BASE/app" ]]; then
  rm -rf -- "$BASE/app.previous"
  mv -- "$BASE/app" "$BASE/app.previous"
  echo "previous release kept at $BASE/app.previous"
fi
mv -- "$STAGE/app" "$BASE/app"

install -d -m 0700 /etc/blackbox
if [[ ! -f /etc/blackbox/blackbox.env ]]; then
  TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  sed "s|@TOKEN@|$TOKEN|" "$HERE/blackbox.env.example" > /etc/blackbox/blackbox.env
  chmod 0600 /etc/blackbox/blackbox.env
  echo "new access token written to /etc/blackbox/blackbox.env (BLACKBOX_TOKEN)"
fi
install -m 0644 "$HERE/blackbox.service" /etc/systemd/system/blackbox.service
install -m 0644 "$HERE/blackbox-library.service" /etc/systemd/system/blackbox-library.service
systemctl daemon-reload
systemctl enable blackbox-library.service blackbox.service
systemctl restart blackbox-library.service blackbox.service
sleep 3
systemctl --no-pager --lines=5 status blackbox-library.service blackbox.service || true
echo "BLACKBOX: http://$(hostname -I | awk '{print $1}'):8765/"
