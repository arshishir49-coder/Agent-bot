import os
import unittest
from unittest import mock

from bot import Bot
from checker import check

CHAT = {"id": -100, "username": "mychannel"}


class BotTest(unittest.TestCase):
    def setUp(self):
        os.environ.pop("GEMINI_API_KEY", None)
        self.calls = []
        self.bot = Bot("t", 1, "@MyChannel", api=lambda m, **p: self.calls.append((m, p)))

    def press(self, user=1):
        data = self.calls[-1][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.bot.handle({"callback_query": {"id": "q", "from": {"id": user}, "data": data}})

    def test_check_skips_links(self):
        fixed, problems = check("ভূল।  teh http://x.com/teh")
        self.assertEqual(fixed, "ভুল। the http://x.com/teh")
        self.assertEqual(len(problems), 3)

    def test_edit_needs_owner_approval(self):
        self.bot.handle({"channel_post": {"chat": CHAT, "message_id": 5, "text": "সুধু"}})
        self.assertEqual(self.calls[-1][1]["chat_id"], 1)
        before = len(self.calls)
        self.press(user=2)
        self.assertEqual(len(self.calls), before)
        self.press()
        edit = [p for m, p in self.calls if m == "editMessageText"]
        self.assertEqual(edit[0]["text"], "শুধু")

    def test_formatted_post_is_not_edited(self):
        self.bot.handle({"channel_post": {"chat": CHAT, "message_id": 5, "text": "teh",
                                          "entities": [{"type": "bold"}]}})
        self.assertNotIn("reply_markup", self.calls[-1][1])

    def test_photo_post(self):
        self.bot.handle({"message": {"chat": {"type": "private"}, "from": {"id": 1},
                                     "text": "https://e.com/a.jpg\nTitle <1>\nBody"}})
        self.assertEqual(self.calls[-1][1]["caption"], "<b>Title &lt;1&gt;</b>\n\nBody")
        self.press()
        self.assertIn(("sendPhoto", "@MyChannel"), [(m, p.get("chat_id")) for m, p in self.calls])

    def test_ai_fix_and_failure(self):
        with mock.patch("ai.enabled", return_value=True):
            with mock.patch("ai.ask", return_value='{"fixed": "I am here", "problems": ["grammar"]}'):
                self.assertEqual(check("I is here"), ("I am here", ["grammar"]))
            with mock.patch("ai.ask", side_effect=RuntimeError("quota")):
                fixed, problems = check("hello")
                self.assertEqual(fixed, "hello")
                self.assertIn("quota", problems[0])


if __name__ == "__main__":
    unittest.main()
