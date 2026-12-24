"""Reads the active source with the user account and forwards new posts."""
import asyncio
import logging
import time

from telethon import errors

log = logging.getLogger("publisher")

ALBUM_SETTLE = 10  # seconds to wait so that all parts of an album have arrived
BATCH = 100
MAX_ATTEMPTS = 5
PERMISSION_ERRORS = (
    errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError,
    errors.UserBannedInChannelError, errors.ChannelPrivateError,
)


def channel_id_of(peer):
    return getattr(peer, "channel_id", None) or peer.id


def destination_peer(value):
    return int(value) if value.lstrip("-").isdigit() else value


def group_albums(messages):
    groups = []
    for m in messages:
        if groups and m.grouped_id and groups[-1][0].grouped_id == m.grouped_id:
            groups[-1].append(m)
        else:
            groups.append([m])
    return groups


class Publisher:
    def __init__(self, user, db, notify, now=time.time):
        self.user = user
        self.db = db
        self.notify = notify
        self.now = now
        self.lock = asyncio.Lock()
        self.attempts = {}
        self.last_error = ""

    async def record(self, level, text):
        log.log(logging.ERROR if level == "ERROR" else logging.INFO, text)
        if level == "ERROR":
            if text == self.last_error:
                return  # do not repeat the same error every poll
            self.last_error = text
        self.db.log(level, text)
        if level == "ERROR":
            try:
                await self.notify("⚠️ " + text)
            except Exception:
                log.exception("could not notify the owner")

    async def latest_id(self, peer):
        messages = await self.user.get_messages(peer, limit=1)
        return messages[0].id if messages else 0

    async def publish_once(self):
        """Publish what is new. Returns extra seconds to wait (rate limit)."""
        async with self.lock:
            try:
                await self._publish()
            except errors.FloodWaitError as e:
                await self.record("ERROR", f"Telegram rate limit: waiting {e.seconds} s")
                return e.seconds + 1
            except Exception as e:
                await self.record("ERROR", f"Publishing failed: {type(e).__name__}: {e}")
        return 0

    async def _publish(self):
        if self.db.get("enabled", "1") != "1":
            return
        row = self.db.source(self.db.get("active"))
        destination = self.db.get("destination")
        if not row or not destination:
            return
        username, source_id, _, cursor = row
        source = await self.user.get_input_entity(username)
        if channel_id_of(source) != source_id:
            raise RuntimeError(f"@{username} now belongs to another channel. Remove and add it again.")
        messages = list(await self.user.get_messages(source, min_id=cursor, reverse=True, limit=BATCH))
        groups = group_albums(messages)
        # A full batch may end in the middle of an album: leave it for the next round.
        if len(messages) == BATCH and len(groups) > 1 and groups[-1][0].grouped_id:
            groups.pop()
        for group in groups:
            if group[-1].grouped_id and self.now() - group[-1].date.timestamp() < ALBUM_SETTLE:
                break
            if not await self._publish_group(username, source_id, source, destination, group):
                break
            self.db.set_cursor(username, group[-1].id)

    async def _publish_group(self, username, source_id, source, destination, group):
        """Forward one post or album. True means the cursor may move past it."""
        ids = [m.id for m in group
               if getattr(m, "action", None) is None  # skip "channel renamed" etc.
               and not self.db.seen(source_id, m.id, destination)]
        if not ids:
            return True
        link = f"https://t.me/{username}/{ids[0]}"
        if any(getattr(m, "noforwards", False) for m in group):
            await self.record("INFO", f"Skipped protected post {link}")
            return True
        try:
            # A native forward keeps media, albums, formatting and the source header.
            await self.user.forward_messages(destination_peer(destination), ids, from_peer=source)
        except (errors.ChatForwardsRestrictedError, errors.MessageIdInvalidError) as e:
            await self.record("ERROR", f"Skipped {link}: {type(e).__name__}")
            return True
        except errors.FloodWaitError:
            raise
        except PERMISSION_ERRORS as e:
            await self.record("ERROR", f"No permission ({type(e).__name__}). Check the destination admin rights.")
            return False
        except Exception as e:
            key = (source_id, ids[0], destination)
            self.attempts[key] = self.attempts.get(key, 0) + 1
            give_up = self.attempts[key] >= MAX_ATTEMPTS
            await self.record("ERROR", f"{'Gave up on' if give_up else 'Will retry'} {link}: {type(e).__name__}: {e}")
            return give_up
        self.db.mark(source_id, ids, destination)
        self.last_error = ""
        await self.record("INFO", f"Published {link} ({len(ids)} message(s))")
        return True
