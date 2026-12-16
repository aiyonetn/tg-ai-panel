#!/usr/bin/env python3
"""+447862617899 hesabı için giriş/kayıt yardımcısı (çalışma alanı içinde oturum tutar).

Kullanım:
  hesap_giris.py kod-gonder
  hesap_giris.py giris <kodu>
  hesap_giris.py sifre [--dosya PATH]   # 2FA; PATH yoksa arastirma/.2fa veya TG_2FA
  hesap_giris.py durum
"""
import asyncio
import json
import os
import sys
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError, PhoneNumberUnoccupiedError

BASE = Path(__file__).resolve().parent
ENV_FILE = Path.home() / "telegram-user" / ".env"
PHONE = "+447862617899"
SESSION = BASE / "hesap_447862617899"
STATE = BASE / ".hesap_ekle.json"


def load_env() -> None:
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def st() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def make_client() -> TelegramClient:
    load_env()
    return TelegramClient(str(SESSION), int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])


def show_me(me) -> None:
    print("GIRIS_OK", "id=", me.id, "ad=", getattr(me, "first_name", None),
          "kullanici=", getattr(me, "username", None),
          "telefon=", getattr(me, "phone", None),
          "premium=", bool(getattr(me, "premium", False)))


async def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "durum"
    c = make_client()
    await c.connect()
    try:
        if cmd == "kod-gonder":
            r = await c.send_code_request(PHONE)
            STATE.write_text(json.dumps({"phone": PHONE, "hash": r.phone_code_hash}))
            print("KOD_GONDERILDI", type(r.type).__name__,
                  "| timeout:", getattr(r, "timeout", None),
                  "| next:", type(getattr(r, "next_type", None)).__name__)
        elif cmd == "giris":
            code = sys.argv[2].strip().replace(" ", "")
            h = st().get("hash")
            try:
                u = await c.sign_in(phone=PHONE, code=code, phone_code_hash=h)
                show_me(u)
            except SessionPasswordNeededError:
                print("2FA_GEREKLI")
            except PhoneNumberUnoccupiedError:
                u = await c.sign_up(code=code, first_name="Eren", last_name="", phone=PHONE, phone_code_hash=h)
                print("KAYIT_EDILDI")
                show_me(u)
            print("durum:", "YETKILI" if await c.is_user_authorized() else "YETKISIZ")
        elif cmd == "sifre":
            pw = None
            if len(sys.argv) >= 4 and sys.argv[2] == "--dosya":
                pw = Path(sys.argv[3]).read_text().strip()
            elif len(sys.argv) >= 3 and not sys.argv[2].startswith("-"):
                pw = sys.argv[2]
            else:
                f = BASE / ".2fa"
                if f.exists():
                    pw = f.read_text().strip()
                elif os.environ.get("TG_2FA"):
                    pw = os.environ["TG_2FA"]
            if not pw:
                print("2FA sifresi yok (--dosya, arastirma/.2fa veya TG_2FA)")
                return
            u = await c.sign_in(password=pw)
            show_me(u)
            print("durum:", "YETKILI" if await c.is_user_authorized() else "YETKISIZ")
        elif cmd == "durum":
            auth = await c.is_user_authorized()
            print("YETKILI" if auth else "YETKISIZ")
            if auth:
                show_me(await c.get_me())
                print("dc_id:", c.session.dc_id, "server:", c.session.server_address)
        else:
            print("bilinmeyen komut:", cmd)
    finally:
        await c.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
