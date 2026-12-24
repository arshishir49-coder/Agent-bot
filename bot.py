"""Telegram channel agent: checks posts, reports to the owner, builds photo posts."""
import html
import json
import os
import time
import urllib.error
import urllib.request

import ai
from checker import check


def load_env(path=".env"):
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


# Entities Telegram re-detects by itself, so editing the text does not lose them.
AUTO_ENTITIES = {"url", "mention", "hashtag", "cashtag", "bot_command", "email", "phone_number"}


class Bot:
    def __init__(self, token, owner_id, channel, api=None):
        self.token = token
        self.owner_id = owner_id
        self.channel = channel.strip()
        self.api = api or self._request
        self.pending = {}
        self.counter = 0

    def _request(self, method, **params):
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=70) as res:
                return json.load(res)["result"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method}: {e.read().decode(errors='replace')}") from None

    def tell(self, text, **extra):
        return self.api("sendMessage", chat_id=self.owner_id, text=text[:4096], **extra)

    def remember(self, action):
        self.counter += 1
        key = f"{int(time.time())}-{self.counter}"
        self.pending[key] = action
        return key

    def buttons(self, key, yes):
        return {"inline_keyboard": [[
            {"text": yes, "callback_data": f"y:{key}"},
            {"text": "বাতিল", "callback_data": f"n:{key}"},
        ]]}

    def is_my_channel(self, chat):
        name = "@" + chat.get("username", "")
        return str(chat.get("id")) == self.channel or name.lower() == self.channel.lower()

    def handle(self, update):
        if "callback_query" in update:
            self.on_button(update["callback_query"])
        elif "message" in update:
            self.on_private(update["message"])
        else:
            post = update.get("channel_post") or update.get("edited_channel_post")
            if post and self.is_my_channel(post["chat"]):
                self.on_post(post)

    def on_post(self, post):
        field = "text" if "text" in post else "caption"
        original = post.get(field)
        if not original:
            return
        fixed, problems = check(original)
        if not problems:
            return
        report = f"পোস্ট #{post['message_id']}-এ সমস্যা:\n- " + "\n- ".join(problems)
        entities = post.get("entities" if field == "text" else "caption_entities", [])
        formatted = any(e["type"] not in AUTO_ENTITIES for e in entities)
        if fixed == original:
            self.tell(report)
        elif formatted:
            self.tell(f"{report}\n\nপোস্টে bold/link ফরম্যাটিং আছে, তাই নিজে ঠিক করছি না। প্রস্তাব:\n\n{fixed}")
        elif len(report) + len(fixed) > 4000:
            self.tell(report + "\n\nপোস্টটা অনেক বড়, হাতে ঠিক করে নিন।")
        else:
            key = self.remember({"type": "edit", "field": field, "chat": post["chat"]["id"],
                                 "message": post["message_id"], "value": fixed})
            self.tell(f"{report}\n\nঠিক করা লেখা:\n\n{fixed}",
                      reply_markup=self.buttons(key, "ঠিক করো"))

    def on_private(self, message):
        if message["chat"].get("type") != "private":
            return
        user = message.get("from", {}).get("id")
        text = message.get("text", "").strip()
        if user != self.owner_id:
            if text == "/start":
                self.api("sendMessage", chat_id=user, text=f"আপনার Telegram ID: {user}")
            return
        first, _, rest = text.partition("\n")
        parts = first.split(maxsplit=1)
        if not parts or not parts[0].startswith(("http://", "https://")):
            if ai.enabled() and text and not text.startswith("/"):
                self.tell(ai.ask(ai.CHAT, text) or "উত্তর পাওয়া যায়নি।")
            else:
                self.tell("পোস্ট বানাতে এভাবে পাঠান:\n\nছবির লিংক\nশিরোনাম\nবিস্তারিত লেখা")
            return
        body = "\n".join(parts[1:] + [rest]).strip()
        if body and ai.enabled():
            try:
                written = ai.ask(ai.WRITE, body)
                if written and len(written) <= 1000:
                    body = written
            except Exception as e:
                self.tell(f"AI দিয়ে সাজানো যায়নি, আপনার লেখাই রাখছি।\n{e}")
        title, _, details = body.partition("\n")
        if len(body) > 1000:
            self.tell("লেখাটা বড়। ছবির নিচে ১০০০ অক্ষরের মধ্যে রাখুন।")
            return
        caption = f"<b>{html.escape(title)}</b>" if title else ""
        if details.strip():
            caption += "\n\n" + html.escape(details.strip())
        photo = {"photo": parts[0], "caption": caption, "parse_mode": "HTML"}
        key = self.remember({"type": "post", "photo": photo})
        problems = [] if ai.enabled() else check(body)[1]
        self.api("sendPhoto", chat_id=self.owner_id,
                 reply_markup=self.buttons(key, "চ্যানেলে পোস্ট করো"), **photo)
        if problems:
            self.tell("প্রিভিউতে সমস্যা:\n- " + "\n- ".join(problems))

    def on_button(self, query):
        if query["from"]["id"] != self.owner_id:
            return
        choice, _, key = query.get("data", "").partition(":")
        action = self.pending.pop(key, None)
        try:
            self.api("answerCallbackQuery", callback_query_id=query["id"])
        except RuntimeError:
            pass  # old button presses cannot be answered
        if action is None:
            self.tell("এই বোতামের মেয়াদ শেষ।")
        elif choice != "y":
            self.tell("বাতিল করা হলো।")
        elif action["type"] == "edit":
            method = "editMessageText" if action["field"] == "text" else "editMessageCaption"
            self.api(method, chat_id=action["chat"], message_id=action["message"],
                     **{action["field"]: action["value"]})
            self.tell("পোস্ট ঠিক করা হয়েছে।")
        else:
            self.api("sendPhoto", chat_id=self.channel, **action["photo"])
            self.tell("চ্যানেলে পোস্ট হয়েছে।")

    def run(self):
        offset = 0
        while True:
            try:
                updates = self.api("getUpdates", offset=offset, timeout=50, allowed_updates=[
                    "message", "channel_post", "edited_channel_post", "callback_query"])
            except Exception as e:
                print("getUpdates failed:", str(e).replace(self.token, "***"))
                time.sleep(5)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    self.handle(update)
                except Exception as e:
                    error = str(e).replace(self.token, "***")
                    print("error:", error)
                    try:
                        self.tell("বটে সমস্যা হয়েছে:\n" + error)
                    except Exception:
                        pass


def main():
    load_env()
    missing = [k for k in ("BOT_TOKEN", "OWNER_ID", "CHANNEL_ID") if not os.environ.get(k)]
    if "BOT_TOKEN" in missing:
        raise SystemExit("BOT_TOKEN দিন (.env ফাইলে)।")
    if missing:
        print("বাকি আছে:", ", ".join(missing), "- বটে /start দিলে আপনার ID পাবেন।")
    print("Bot চলছে...")
    Bot(os.environ["BOT_TOKEN"], int(os.environ.get("OWNER_ID") or 0),
        os.environ.get("CHANNEL_ID", "")).run()


if __name__ == "__main__":
    main()
