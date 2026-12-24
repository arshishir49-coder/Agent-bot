import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from telethon import errors  # noqa: E402

from commands import Commands  # noqa: E402
from login import save_session  # noqa: E402
from publisher import Publisher  # noqa: E402
from storage import Storage  # noqa: E402


def post(i, group=None, **extra):
    return NS(id=i, grouped_id=group, date=datetime(2020, 1, 1, tzinfo=timezone.utc),
              action=None, noforwards=False, **extra)


class FakeUser:
    def __init__(self):
        self.ids = {"newsone": 11, "newstwo": 22, "mychannel": 99}
        self.posts = {11: [post(1)], 22: [post(5)]}
        self.sent = []
        self.error = None

    async def get_entity(self, name):
        cid = self.ids[name]
        return NS(id=cid, broadcast=True, username=name, title=name.title(), noforwards=False)

    async def get_input_entity(self, name):
        return NS(channel_id=self.ids[name])

    async def get_messages(self, peer, limit, min_id=0, reverse=False):
        found = [m for m in self.posts.get(peer.channel_id, []) if m.id > min_id]
        return found[:limit] if reverse else found[::-1][:limit]

    async def get_permissions(self, entity, who):
        return NS(is_creator=True, is_admin=True, post_messages=True)

    async def forward_messages(self, dest, ids, from_peer):
        if self.error:
            raise self.error
        self.sent.append((dest, ids, from_peer.channel_id))


class PublisherTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.user, self.db, self.notes = FakeUser(), Storage(":memory:"), []

        async def notify(text):
            self.notes.append(text)

        self.publisher = Publisher(self.user, self.db, notify)
        self.commands = Commands(self.user, self.db, self.publisher)
        await self.run_command("/addsource @newsone")
        await self.run_command("/setdest @mychannel")

    async def run_command(self, text):
        return await self.commands.run(text)

    def add(self, *posts, channel=11):
        self.user.posts[channel] += posts

    async def test_new_posts_and_albums_once(self):
        await self.publisher.publish_once()
        self.assertEqual(self.user.sent, [])  # no old posts
        self.add(post(2), post(3, 7), post(4, 7))
        await self.publisher.publish_once()
        await self.publisher.publish_once()
        self.assertEqual(self.user.sent, [("mychannel", [2], 11), ("mychannel", [3, 4], 11)])

    async def test_dedup_even_if_cursor_rewinds(self):
        self.add(post(2))
        await self.publisher.publish_once()
        self.db.set_cursor("newsone", 0)
        self.user.posts[11] = [post(2)]
        await self.publisher.publish_once()
        self.assertEqual(len(self.user.sent), 1)

    async def test_permission_error_retries_later(self):
        self.add(post(2))
        self.user.error = errors.ChatWriteForbiddenError(request=None)
        await self.publisher.publish_once()
        await self.publisher.publish_once()
        self.assertEqual(len(self.notes), 1)
        self.user.error = None
        await self.publisher.publish_once()
        self.assertEqual(self.user.sent, [("mychannel", [2], 11)])

    async def test_flood_wait(self):
        self.add(post(2))
        self.user.error = errors.FloodWaitError(request=None, capture=120)
        self.assertEqual(await self.publisher.publish_once(), 121)
        self.assertEqual(self.db.source("newsone")[3], 1)

    async def test_protected_post_is_skipped(self):
        protected = post(2)
        protected.noforwards = True
        self.add(protected, post(3))
        await self.publisher.publish_once()
        self.assertEqual(self.user.sent, [("mychannel", [3], 11)])

    async def test_every_command(self):
        for command in ["/help", "/start", "/sources", "/source", "/status", "/logs", "/errors"]:
            self.assertTrue(await self.run_command(command))
        await self.run_command("/addsource https://t.me/newstwo")
        self.assertIn("newsone", await self.run_command("/source"))
        await self.run_command("/setsource@MyBot @newstwo")
        self.assertIn("newstwo", await self.run_command("/source"))
        await self.run_command("/disable")
        self.add(post(6), channel=22)
        await self.publisher.publish_once()
        await self.run_command("/enable")
        await self.publisher.publish_once()
        self.assertEqual(self.user.sent, [])
        await self.run_command("/removesource @newstwo")
        self.assertEqual(await self.run_command("/source"), "No active source.")
        self.assertIn("public channel", await self.run_command("/addsource !!"))
        self.assertIn("cannot", await self.run_command("/setdest @newsone"))


class StorageTest(unittest.TestCase):
    def test_settings_and_session_persist(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.db")
            Storage(path).set("destination", "x")
            self.assertEqual(Storage(path).get("destination"), "x")
            env = Path(folder) / ".env"
            env.write_text("API_ID=1\nTG_SESSION=\n")
            save_session("abc", env)
            self.assertEqual(env.read_text(), "API_ID=1\nTG_SESSION=abc\n")


if __name__ == "__main__":
    unittest.main()
