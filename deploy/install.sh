#!/usr/bin/env bash
# Install or upgrade on Raspberry Pi OS. Run from the project folder: sudo deploy/install.sh
set -euo pipefail
umask 022

[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
src="$(cd "$(dirname "$0")/.." && pwd)"
dest=/opt/geeni-lights
conf=/etc/geeni-lights.env

python3 -c 'import sys, ensurepip; assert sys.version_info >= (3, 11)' 2>/dev/null || {
    apt-get update
    apt-get install -y python3 python3-venv
}
python3 -c 'import sys; assert sys.version_info >= (3, 11)' 2>/dev/null || {
    echo "Python 3.11+ is required (Raspberry Pi OS Bookworm or newer)." >&2; exit 1; }

id geeni &>/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin geeni

install -d "$dest"
rm -rf "$dest/app"
cp -r "$src/app" "$src/requirements.txt" "$dest/"
find "$dest/app" -name __pycache__ -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$dest/app" "$dest/requirements.txt"

[[ -x "$dest/.venv/bin/pip" ]] || python3 -m venv "$dest/.venv"
"$dest/.venv/bin/pip" install --quiet -r "$dest/requirements.txt"

# Never overwrite existing credentials on upgrade.
[[ -f $conf ]] || install -m 600 "$src/.env.example" "$conf"

install -m 644 "$src/deploy/geeni-lights.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable geeni-lights
systemctl restart geeni-lights

echo
echo "Installed. Next:"
echo "  1. Add your keys:   sudo nano $conf && sudo systemctl restart geeni-lights"
echo "  2. Publish to your tailnet:   sudo tailscale serve --bg 8000"
