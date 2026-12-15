#!/usr/bin/env bash
# LoadTop bot - Ubuntu/Debian server setup. Run as root:  sudo bash deploy/setup.sh
set -euo pipefail
APP=/opt/loadtop-bot
SRC="$(cd "$(dirname "$0")/.." && pwd)"

apt-get update
apt-get install -y python3 python3-venv python3-pip tesseract-ocr poppler-utils tzdata

id loadtop >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin loadtop
mkdir -p "$APP"
if [ "$SRC" != "$APP" ]; then
  cp -r "$SRC"/. "$APP"/
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --upgrade pip -q
"$APP/.venv/bin/pip" install -r "$APP/requirements.txt" -q

if [ ! -f "$APP/config.json" ]; then
  cp "$APP/config.example.json" "$APP/config.json"
  echo ">>> $APP/config.json yaratildi - bot_token, owner_id, api_id, api_hash ni kiriting."
fi
chown -R loadtop:loadtop "$APP"
chmod 600 "$APP/config.json"

cp "$APP/deploy/loadtop.service" /etc/systemd/system/loadtop.service
systemctl daemon-reload
systemctl enable loadtop
echo
echo "Tayyor. Keyingi qadamlar / Next steps:"
echo "  1) nano $APP/config.json        # sirlarni kiriting / fill in secrets"
echo "  2) user.session ni ko'chiring yoki botda /login qiling / copy user.session or use /login"
echo "  3) systemctl start loadtop && journalctl -u loadtop -f"
