"""Run once: logs in your user account and saves TG_SESSION into .env."""
import asyncio
import os

from telethon import TelegramClient
from telethon.sessions import StringSession

from config import ENV_FILE, load_env, require


def save_session(value, path=ENV_FILE):
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    lines = [line for line in lines if not line.startswith("TG_SESSION=")]
    path.write_text("\n".join(lines + [f"TG_SESSION={value}"]) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


async def main():
    load_env()
    client = TelegramClient(StringSession(), int(require("API_ID")), require("API_HASH"))
    await client.start()  # asks for phone, code and 2FA password
    save_session(client.session.save())
    me = await client.get_me()
    print(f"Saved. Your OWNER_ID is {me.id} (use it if this is also your admin account).")
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
