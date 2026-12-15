# -*- coding: utf-8 -*-
"""Telegram akkauntingizga bir marta kirish (hamma kanal/guruhlarni o'qish uchun).
Kod va parolni faqat o'zingiz kiriting. Natija: user.session (shu papkada, hech kimga bermang)."""
import asyncio
import os
import sys

from telethon import TelegramClient

import load_bot as lb


async def main():
    cfg = lb.load_json(lb.CONFIG, {})
    print("=" * 60)
    print("Hamma kanal va guruhlarni o'qish uchun Telegram akkauntingizga kirish.")
    print("1) https://my.telegram.org ga telefon raqamingiz bilan kiring")
    print("2) 'API development tools' -> istalgan nom bilan ilova yarating")
    print("3) u yerdagi api_id va api_hash ni shu yerga kiriting")
    print("=" * 60)
    while not str(cfg.get("api_id", "")).isdigit():
        cfg["api_id"] = input("api_id (faqat raqam): ").strip()
    while len(cfg.get("api_hash", "")) < 20:
        cfg["api_hash"] = input("api_hash: ").strip()
    client = TelegramClient(lb.USER_SESSION, int(cfg["api_id"]), cfg["api_hash"])
    print("\nTelefon raqamni +998901234567 ko'rinishida yozing, keyin Telegramga kelgan kodni.")
    await client.start()
    me = await client.get_me()
    await client.disconnect()
    cur = lb.load_json(lb.CONFIG, {})
    cur["api_id"], cur["api_hash"] = int(cfg["api_id"]), cfg["api_hash"]
    lb.save_json(lb.CONFIG, cur)
    print(f"\n✅ Kirildi: {me.first_name}. Asosiy bot 1 daqiqa ichida hamma kanallarni kuzatishni boshlaydi.")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    asyncio.run(main())
