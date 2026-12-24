"""Telegram Auto Publisher. Run: python bot.py"""
import asyncio
import fcntl
import logging
import os

from telethon import TelegramClient, events
from telethon.sessions import StringSession

from commands import Commands
from config import Config
from publisher import Publisher
from storage import Storage

log = logging.getLogger("bot")


async def publish_loop(publisher, seconds):
    while True:
        extra = await publisher.publish_once()
        await asyncio.sleep(max(seconds, extra))


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("telethon").setLevel(logging.WARNING)
    os.umask(0o077)  # database and session files are readable by this user only
    config = Config.load()
    config.data_dir.mkdir(parents=True, exist_ok=True)

    instance_lock = open(config.data_dir / "bot.lock", "w")
    try:
        fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("The bot is already running.")

    db = Storage(config.data_dir / "publisher.db")
    user = TelegramClient(StringSession(config.session), config.api_id, config.api_hash,
                          flood_sleep_threshold=60)
    bot = TelegramClient(str(config.data_dir / "bot"), config.api_id, config.api_hash,
                         flood_sleep_threshold=60)
    await user.connect()
    if not await user.is_user_authorized():
        raise SystemExit("TG_SESSION is not valid. Run: python login.py")
    await bot.start(bot_token=config.bot_token)
    await user.get_dialogs()  # lets private destination IDs be resolved

    async def notify(text):
        await bot.send_message(config.owner_id, text, parse_mode=None, link_preview=False)

    publisher = Publisher(user, db, notify)
    commands = Commands(user, db, publisher)

    @bot.on(events.NewMessage(incoming=True))
    async def on_message(event):
        if not event.is_private or event.sender_id != config.owner_id:
            return
        reply = await commands.run(event.raw_text)
        await event.reply(reply[:4000], parse_mode=None, link_preview=False)

    log.info("Auto publisher is running")
    task = asyncio.create_task(publish_loop(publisher, config.poll_seconds))
    try:
        await bot.run_until_disconnected()
    finally:
        task.cancel()
        await user.disconnect()
        await bot.disconnect()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
