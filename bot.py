"""Telegram channel agent: checks posts, reports to the owner, chats with the owner."""
import json
import os
import time
import urllib.error
import urllib.request
import uuid

import ai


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
    def __init__(self, token, owner_id, channel, api=None, store=None, upload=None):
        self.token = token
        self.owner_id = owner_id
        self.channel = channel.strip()
        self.api = api or self._request
        self.upload = upload or self._upload
        self.pending = {}
        self.counter = 0
        self.history = []
        self.store = store
        self.posts = {}
        if store and os.path.exists(store):
            with open(store, encoding="utf-8") as f:
                self.posts = {int(k): v for k, v in json.load(f).items()}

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

    def _upload(self, mime, data):
        """Send a new picture to the owner; returns the Telegram message."""
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n"
                f"{self.owner_id}\r\n--{boundary}\r\nContent-Disposition: form-data; "
                f"name=\"photo\"; filename=\"image\"\r\nContent-Type: {mime}\r\n\r\n").encode()
        body += data + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/sendPhoto", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                return json.load(res)["result"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"sendPhoto: {e.read().decode(errors='replace')}") from None

    def picture(self, prompt):
        """Generate a picture, preview it, and return its Telegram file_id."""
        try:
            sent = self.upload(*ai.image(prompt))
        except Exception as e:
            self.tell(f"ছবি বানানো যায়নি, শুধু লেখা দিচ্ছি।\n{e}".replace(self.token, "***"))
            return None
        return sent["photo"][-1]["file_id"]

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

    def save_post(self, message_id, text):
        """Remember recent posts: the Bot API cannot read channel history."""
        if text is None:
            self.posts.pop(message_id, None)
        else:
            self.posts[message_id] = text
        for old in sorted(self.posts)[:-50]:
            del self.posts[old]
        if self.store:
            with open(self.store, "w", encoding="utf-8") as f:
                json.dump(self.posts, f, ensure_ascii=False)

    def chat(self, message):
        recent = [{"id": i, "text": self.posts[i][:500]} for i in sorted(self.posts)[-20:]]
        data = {"recent_posts": recent, "history": self.history[-10:], "message": message}
        answer = json.loads(ai.ask(ai.CHAT, json.dumps(data, ensure_ascii=False), as_json=True))
        reply = str(answer.get("reply") or "")
        action, text = answer.get("action"), str(answer.get("text") or "").strip()
        self.history += [{"owner": message}, {"agent": reply, "action": action, "text": text[:500]}]
        self.history = self.history[-10:]
        if reply:
            self.tell(reply)
        if action not in ("post", "edit", "delete"):
            if not reply:
                self.tell("উত্তর পাওয়া যায়নি।")
            return
        message_id = None
        if action != "post":
            try:
                message_id = int(answer.get("message_id"))
            except (TypeError, ValueError):
                self.tell("কোন পোস্ট? পোস্টের লিংক দিন।")
                return
        if action != "delete" and not 0 < len(text) <= 4096:
            self.tell("লেখা খালি বা ৪০৯৬ অক্ষরের বেশি, তাই করা গেল না।")
            return
        if action == "delete":
            preview = self.posts.get(message_id, "(এই পোস্টের লেখা আমার কাছে নেই)")
            question, yes = f"পোস্ট #{message_id} মুছে দেব? এটা আর ফেরানো যাবে না।", "মুছে দাও"
        elif action == "edit":
            preview = text
            question, yes = f"পোস্ট #{message_id}-এর লেখা বদলে এটা দেব?", "বদলাও"
        else:
            preview = text
            question, yes = "এটা চ্যানেলে পোস্ট করব?", "পোস্ট করো"
        photo = None
        prompt = str(answer.get("image_prompt") or "")
        if action == "post" and prompt and len(text) <= 1024:
            photo = self.picture(prompt)
        key = self.remember({"type": action, "message": message_id, "text": text, "photo": photo})
        self.tell(preview)
        self.tell(question, reply_markup=self.buttons(key, yes))

    def execute(self, action):
        kind, message_id = action["type"], action["message"]
        if kind == "post":
            if action.get("photo"):
                sent = self.api("sendPhoto", chat_id=self.channel, photo=action["photo"],
                                caption=action["text"])
            else:
                sent = self.api("sendMessage", chat_id=self.channel, text=action["text"])
            self.save_post(sent["message_id"], action["text"])
            self.tell("চ্যানেলে পোস্ট হয়েছে।")
        elif kind == "delete":
            self.api("deleteMessage", chat_id=self.channel, message_id=message_id)
            self.save_post(message_id, None)
            self.tell("পোস্ট মুছে দেওয়া হয়েছে।")
        else:
            target = {"chat_id": self.channel, "message_id": message_id}
            field = action.get("field", "text")
            try:
                if field == "text":
                    self.api("editMessageText", text=action["text"], **target)
                else:
                    self.api("editMessageCaption", caption=action["text"], **target)
            except RuntimeError as e:
                if field != "text" or "no text in the message" not in str(e):
                    raise
                self.api("editMessageCaption", caption=action["text"], **target)
            self.save_post(message_id, action["text"])
            self.tell("পোস্ট ঠিক করা হয়েছে।")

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
        if self.posts.get(post["message_id"]) == original:
            return  # already seen, for example our own edit coming back
        self.save_post(post["message_id"], original)
        fixed, problems = ai.check(original)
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
            key = self.remember({"type": "edit", "field": field,
                                 "message": post["message_id"], "text": fixed})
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
        if text == "/start":
            self.tell("হ্যালো! আমি আপনার AI agent। বলুন, কী করতে হবে?")
        elif text:
            self.chat(text)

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
        else:
            self.execute(action)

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
    missing = [k for k in ("BOT_TOKEN", "OWNER_ID", "CHANNEL_ID", "GEMINI_API_KEY") if not os.environ.get(k)]
    if "BOT_TOKEN" in missing:
        raise SystemExit("BOT_TOKEN দিন (.env ফাইলে)।")
    if "GEMINI_API_KEY" in missing:
        raise SystemExit("GEMINI_API_KEY দিন (.env ফাইলে)।")
    if missing:
        print("বাকি আছে:", ", ".join(missing), "- বটে /start দিলে আপনার ID পাবেন।")
    print("Bot চলছে...")
    Bot(os.environ["BOT_TOKEN"], int(os.environ.get("OWNER_ID") or 0),
        os.environ.get("CHANNEL_ID", ""), store="posts.json").run()


if __name__ == "__main__":
    main()
