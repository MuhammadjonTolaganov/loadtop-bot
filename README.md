# LoadTop bot

Telegram yuk qidiruvchi bot (USPS / spot yuklar dispetcheri uchun).
Telegram load-finder bot for a trucking dispatcher.

## Nima qiladi / What it does

- Siz a'zo bo'lgan barcha yuk kanallarini, katta yuk guruhlarini (500+ a'zo) va ochiq kanallarni (`t.me/s/...`) kuzatadi.
- Har bir postdan PU/DEL shahar, sana, SOLO/TEAM va VAN/PO ni ajratib oladi. Rasm/PDF (OCR) va Excel/CSV ro'yxatlarni ham o'qiydi.
- Qidiruvingizga (joy + radius + vaqt oralig'i + turi + uskuna) mos yukni alohida xabar qilib yuboradi, "📢 Postni ochish" tugmasi bilan.
- Haydovchi guruhlarini o'tkazib yuboradi, kanallarni 🔕 bilan o'chirish mumkin, bir nechta foydalanuvchini qo'llab-quvvatlaydi.

- Watches every load channel the account is in, large load groups (500+ members) and public `t.me/s/...` channels.
- Parses pickup/delivery city, date, SOLO/TEAM and VAN/PO, including screenshots/PDFs (OCR) and Excel/CSV lists.
- Sends each load that matches a search (location + radius + PU window + type + equipment) as its own message with an "open post" button.

Bot buyruqlari / commands: `/add`, `/list`, `/edit N`, `/del N`, `/scan`, `/chats`, `/login`, `/users`, `/help`.

## Fayllar / Files

| File | |
|---|---|
| `load_bot.py` | the bot |
| `loadparse.py` | load post parser |
| `login.py` | one-time Telegram account login (console) |
| `ocr.ps1` | Windows OCR helper (Windows only) |
| `START_load_bot.bat`, `LOGIN_hamma_kanallar.bat` | Windows launchers |
| `deploy/setup.sh`, `deploy/loadtop.service` | Linux server (systemd) install |
| `config.example.json` | config template — copy to `config.json` |

**Sirlar repoda yo'q / no secrets in the repo:** `config.json`, `user.session`, searches/seen data and logs are in `.gitignore`. Keep them only on the machine that runs the bot.

## Sozlash / Config

`config.example.json` ni `config.json` ga nusxalang va to'ldiring:

- `bot_token` — from @BotFather
- `owner_id` — your Telegram user id
- `api_id`, `api_hash` — from https://my.telegram.org (needed to read your channels/groups)
- `public_channels` — public channels to scrape without login
- `preapproved` — usernames allowed to use the bot without approval

## Linux serverda 24/7 / Run 24/7 on a Linux server (Ubuntu)

```bash
git clone https://github.com/MuhammadjonTolaganov/loadtop-bot.git
cd loadtop-bot
sudo bash deploy/setup.sh                 # installs python, tesseract, venv, systemd unit to /opt/loadtop-bot
sudo nano /opt/loadtop-bot/config.json    # fill in secrets
```

Telegram akkaunt sessiyasi / account session — one of:

1. Copy the existing `user.session` from the Windows PC to `/opt/loadtop-bot/` (e.g. with `scp`), then `sudo chown loadtop:loadtop /opt/loadtop-bot/user.session && sudo chmod 600 /opt/loadtop-bot/user.session`. Stop the Windows bot first — the same session must not run in two places.
2. Or start the bot and send `/login` to it in Telegram (QR login).

```bash
sudo systemctl start loadtop
sudo systemctl status loadtop
journalctl -u loadtop -f                  # live log
```

systemd restarts the bot automatically if it crashes and starts it on boot (`Restart=always`).

OCR on Linux uses `tesseract` + `pdftoppm` (installed by `setup.sh`). If they are missing, image/PDF posts are skipped; text posts still work.

## Windows

Double-click `START_load_bot.bat` (installs `telethon`, `tzdata` on first run, restarts the bot if it stops). `LOGIN_hamma_kanallar.bat` logs in the Telegram account.
