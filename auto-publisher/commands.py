"""Owner commands. Each handler returns the reply text."""
import re
import time

from telethon import errors

from publisher import channel_id_of, destination_peer

HELP = """Commands
/addsource @channel - add a public source channel
/removesource @channel - remove a source
/sources - list sources
/setsource @channel - choose the active source
/source - show the active source
/setdest @channel or -100ID - set the destination
/enable - start auto publishing
/disable - stop auto publishing
/status - show status
/logs - recent activity
/errors - recent errors
/help - this list

Only add channels whose content you are allowed to republish."""

USERNAME = re.compile(r"^(?:https?://t\.me/|t\.me/|@)?([A-Za-z][A-Za-z0-9_]{3,31})/?$")


class CommandError(Exception):
    pass


def parse_username(arg):
    match = USERNAME.match(arg)
    if not match:
        raise CommandError("Give a public channel, for example: @channelname")
    return match.group(1).lower()


class Commands:
    def __init__(self, user, db, publisher):
        self.user = user
        self.db = db
        self.publisher = publisher

    async def run(self, text):
        parts = text.split()
        if not parts or not parts[0].startswith("/"):
            return "Send /help to see the commands."
        name = parts[0][1:].split("@")[0].lower()
        arg = parts[1] if len(parts) > 1 else ""
        handler = getattr(self, "cmd_" + name, None)
        if handler is None:
            return "Unknown command. Send /help."
        try:
            async with self.publisher.lock:
                return await handler(arg)
        except CommandError as e:
            return str(e)
        except errors.FloodWaitError as e:
            return f"Telegram rate limit. Try again in {e.seconds} seconds."
        except Exception as e:
            self.db.log("ERROR", f"/{name} failed: {type(e).__name__}: {e}")
            return f"Could not do that: {type(e).__name__}: {e}"

    async def cmd_start(self, arg):
        return HELP

    async def cmd_help(self, arg):
        return HELP

    async def _channel(self, peer):
        entity = await self.user.get_entity(peer)
        if not getattr(entity, "broadcast", False):
            raise CommandError("That is not a channel.")
        return entity

    async def _activate(self, username):
        """Make a source active, starting from its newest post (no old backlog)."""
        peer = await self.user.get_input_entity(username)
        self.db.set_cursor(username, await self.publisher.latest_id(peer))
        self.db.set("active", username)

    async def cmd_addsource(self, arg):
        username = parse_username(arg)
        if self.db.source(username):
            return f"@{username} is already added."
        entity = await self._channel(username)
        if not getattr(entity, "username", None) and not getattr(entity, "usernames", None):
            raise CommandError("Only public channels can be sources.")
        if getattr(entity, "noforwards", False):
            raise CommandError("That channel does not allow forwarding, so it cannot be a source.")
        if str(channel_id_of(entity)) == self.db.get("destination_id"):
            raise CommandError("The destination cannot also be a source.")
        self.db.add_source(username, channel_id_of(entity), entity.title)
        if not self.db.source(self.db.get("active")):
            await self._activate(username)
            return f"Added @{username} and made it active. Only new posts will be published."
        return f"Added @{username}. Use /setsource @{username} to activate it."

    async def cmd_removesource(self, arg):
        username = parse_username(arg)
        if not self.db.source(username):
            return f"@{username} is not in the list."
        self.db.remove_source(username)
        if self.db.get("active") == username:
            self.db.set("active", "")
            return f"Removed @{username}. No source is active now."
        return f"Removed @{username}."

    async def cmd_sources(self, arg):
        rows = self.db.sources()
        if not rows:
            return "No sources yet. Use /addsource @channel"
        active = self.db.get("active")
        return "\n".join(f"{'✅' if u == active else '▫️'} @{u} - {title}" for u, _, title, _ in rows)

    async def cmd_setsource(self, arg):
        username = parse_username(arg)
        if not self.db.source(username):
            return f"Add it first: /addsource @{username}"
        if self.db.get("active") == username:
            return f"@{username} is already active."
        await self._activate(username)
        return f"Active source: @{username}"

    async def cmd_source(self, arg):
        row = self.db.source(self.db.get("active"))
        return f"Active source: @{row[0]} - {row[2]}" if row else "No active source."

    async def cmd_setdest(self, arg):
        if not re.match(r"^-100\d+$", arg):
            arg = parse_username(arg)
        entity = await self._channel(destination_peer(arg))
        if any(row[1] == channel_id_of(entity) for row in self.db.sources()):
            raise CommandError("A source channel cannot be the destination.")
        rights = await self.user.get_permissions(entity, "me")
        if not (rights.is_creator or (rights.is_admin and rights.post_messages)):
            raise CommandError("Your user account must be an admin there with Post Messages.")
        self.db.set("destination", arg)
        self.db.set("destination_id", channel_id_of(entity))
        return f"Destination: {entity.title}"

    async def cmd_enable(self, arg):
        if self.db.get("enabled", "1") == "1":
            return "Auto publishing is already on."
        active = self.db.get("active")
        if self.db.source(active):
            await self._activate(active)  # do not flood with posts made while off
        self.db.set("enabled", "1")
        return "Auto publishing is ON (from new posts onward)."

    async def cmd_disable(self, arg):
        self.db.set("enabled", "0")
        return "Auto publishing is OFF."

    async def cmd_status(self, arg):
        errors_ = self.db.logs(1, errors_only=True)
        return "\n".join([
            f"Publishing: {'ON' if self.db.get('enabled', '1') == '1' else 'OFF'}",
            f"Active source: {'@' + self.db.get('active') if self.db.get('active') else 'not set'}",
            f"Destination: {self.db.get('destination') or 'not set'}",
            f"Saved sources: {len(self.db.sources())}",
            f"Last error: {self._line(errors_[0]) if errors_ else 'none'}",
        ])

    @staticmethod
    def _line(row):
        at, level, text = row
        return f"{time.strftime('%m-%d %H:%M', time.localtime(at))} {level} {text}"

    def _log_text(self, errors_only):
        rows = self.db.logs(15, errors_only)
        return "\n".join(map(self._line, rows))[-4000:] or "Nothing to show."

    async def cmd_logs(self, arg):
        return self._log_text(False)

    async def cmd_errors(self, arg):
        return self._log_text(True)
