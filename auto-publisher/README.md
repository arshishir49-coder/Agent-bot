# Telegram Auto Publisher

Forwards new posts from an authorized public channel (the **active source**) to your channel.
Forwarding keeps media, albums, captions, formatting, links and the "Forwarded from" source header.

## How it works
- **Your bot** (BotFather) is the admin panel. Only `OWNER_ID` can use it.
- **Your user account** (Telethon session) reads the source and posts to the destination,
  because a bot cannot read channels it has not been added to.
- You can save many sources; **only the active one is published**.
- It starts from new posts. Changing source or re-enabling does not post old messages.
- After a restart it catches up on posts it missed.
- Channels or posts with forwarding restricted are skipped, never copied.

Only republish content you have permission to use.

## Commands
`/addsource @ch` `/removesource @ch` `/sources` `/setsource @ch` `/source`
`/setdest @ch` (or `-100…` ID) `/enable` `/disable` `/status` `/logs` `/errors` `/help`

## Android setup (Termux)
1. Install **Termux** from F-Droid.
2. Get `API_ID` and `API_HASH`: https://my.telegram.org -> API development tools.
3. Create a **new** bot with @BotFather and copy its token.
4. In your destination channel, make sure your own account is owner or admin with **Post Messages**.
5. In Termux:

        pkg update -y
        pkg install -y python git
        git clone https://github.com/arshishir49-coder/Agent-bot
        cd Agent-bot/auto-publisher
        pip install -r requirements.txt
        cp .env.example .env
        nano .env        # API_ID, API_HASH, BOT_TOKEN, OWNER_ID; save: Ctrl+O, Enter, Ctrl+X
        python login.py  # phone with country code, login code, 2FA password
        termux-wake-lock
        python bot.py

6. Open your bot, press **Start**, then send:

        /setdest @your_channel
        /addsource @source_channel
        /status

`login.py` prints your numeric ID; use it as `OWNER_ID`.
Set Termux battery usage to **Unrestricted**. Update with `git pull`, then restart.

## Persistent cloud hosting
A phone can stop background apps. For 24/7 use, take an always-on Linux VPS with a
**persistent disk** (the database must survive restarts). Connect from Termux:
`pkg install openssh`, then `ssh root@SERVER_IP`.

### systemd (run as root on the server)

    apt update && apt install -y python3-venv git
    useradd -r -m publisher
    git clone https://github.com/arshishir49-coder/Agent-bot /opt/Agent-bot
    chown -R publisher: /opt/Agent-bot
    cd /opt/Agent-bot/auto-publisher
    sudo -u publisher python3 -m venv .venv
    sudo -u publisher .venv/bin/pip install -r requirements.txt
    sudo -u publisher cp .env.example .env && chmod 600 .env
    nano .env
    sudo -u publisher .venv/bin/python login.py
    cp deploy/publisher.service /etc/systemd/system/
    systemctl enable --now publisher
    journalctl -u publisher -f

### Docker
Create `.env` (run `login.py` first), then in this folder:

    docker build -t publisher .
    docker run -d --name publisher --restart=always --env-file .env -v publisher-data:/data publisher

Do not put quotes around values in `.env` when using Docker.

## GitHub Actions
The workflow only runs tests. Actions jobs are temporary and are not for hosting bots.

## Security
- Never commit `.env`, `*.session` or `data/`. `TG_SESSION` gives **full access to your account**.
- If it leaks: Telegram -> Settings -> Devices -> end that session, then run `login.py` again.
- Run only one copy of the bot, on one machine.
- Very frequent forwarding can get an account limited by Telegram.

## Limits
- New posts are checked every `POLL_SECONDS` (default 30, minimum 15).
- Later edits and deletions in the source are not copied.
- If the process dies exactly between sending and saving, that one post can repeat.

## Tests
    python -m unittest discover -s tests
