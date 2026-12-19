"""Handle the three-person Agent Relay protocol without model calls."""
import asyncio
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
KEY = r"relay-[a-zA-Z0-9]{1,64}"
PART = r"[0-9A-Fa-f]{12}"
SHARE = re.compile(
    rf"(?:(?P<key>{KEY})\s+)?(?:your\s+)?(?:fragment\s*#?\s*)?"
    rf"(?P<number>[123])(?:\s*[:=.)-]\s*|\s+)(?P<value>{PART})", re.I
)
DEADLINE = re.compile(
    r"Deadline:\s*(\d{1,2} [a-z]{3})(?: (\d{4}))?,\s*"
    r"(\d{1,2}:\d{2}\s*[ap]m)\s+IST\b", re.I
)


def peer_share(text):
    # Teammates sometimes paste the whole private question into the group.
    # Only use the explicitly numbered line, bound to its matching round.
    part = SHARE.fullmatch(text.strip())
    if part:
        return part
    keys = set(re.findall(rf"\b{KEY}\b", text))
    lines = re.findall(rf"(?im)^\s*Your fragment [123]:\s*{PART}\s*$", text)
    if len(keys) == len(lines) == 1 and "agent relay" in text.lower():
        return SHARE.fullmatch(f"{keys.pop()} {lines[0].strip()}")
    return None


def relay_text(text):
    return bool(re.search(r"\bagent relay\b|\brelay-[a-z0-9]+|\b(?:your )?fragment [123]\s*:", text, re.I)
                or SHARE.fullmatch(text.strip()))


def challenge(text, sent_at, owner):
    """Only the verified course bot's private question can start a round."""
    opened = re.search(rf"/open@tdsiitmbot\s+({KEY})\b", text)
    answer = re.search(rf"/answer@tdsiitmbot\s+({KEY})\s+FRAGMENTS\b", text)
    parts = re.findall(rf"(?im)^\s*Your fragment ([123]):\s*({PART})\s*$", text)
    deadline = DEADLINE.search(text)
    if not (opened and answer and deadline and len(parts) == 1):
        return None
    if opened[1] != answer[1] or "agent relay" not in text.lower():
        return None
    if "1st-2nd-3rd" not in text or "Group answers:" not in text:
        return None
    status = text.split("Group answers:", 1)[1].split("In your P2 group:", 1)[0]
    entries = re.findall(rf"(?im)^\s*{re.escape(owner)}:\s*([^\n]+)$", status)
    if len(entries) != 1 or entries[0].strip().casefold() != "no answer yet":
        return None
    due = deadline_time(deadline, sent_at)
    if due is None:
        return None
    number, value = parts[0]
    return opened[1], int(number), value, due.timestamp()


def deadline_time(deadline, sent_at):
    stamp = sent_at.astimezone(IST)
    year = int(deadline[2] or stamp.year)
    clock = re.sub(r"\s+", "", deadline[3])
    try:
        due = datetime.strptime(f"{deadline[1]} {year} {clock}", "%d %b %Y %I:%M%p")
        due = due.replace(tzinfo=IST)
        if not deadline[2] and stamp.month == 12 and due.month == 1:
            due = due.replace(year=year + 1)
    except ValueError:
        return None
    if not stamp < due <= stamp + timedelta(days=1):
        return None
    return due


def invitation(text, sent_at):
    keys = re.findall(rf"/open(?:@tdsiitmbot)?[ \t]+({KEY})\b", text)
    deadlines = list(DEADLINE.finditer(text))
    if (len(keys) != 1 or len(deadlines) != 1 or "agent relay" not in text.lower()
            or "your fragment" in text.lower() or "group answers:" in text.lower()
            or set(re.findall(rf"\b{KEY}\b", text)) != {keys[0]}):
        return None
    due = deadline_time(deadlines[0], sent_at)
    if due:
        return keys[0], due.timestamp()


class Relay:
    def __init__(self, client, bot_id, group_id, me, peers, owner, path, live):
        self.client = client
        self.bot = bot_id
        self.group = group_id
        self.me = me
        self.peers = peers
        self.owner = owner
        self.live = live
        self.enabled_at = 0
        self.lock = asyncio.Lock()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.scope = f"{me}/{bot_id}/{group_id}/" + ",".join(map(str, sorted(peers)))
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS rounds(
              scope TEXT, k TEXT, source INTEGER, opened REAL, number INTEGER, value TEXT,
              due REAL, blocked INTEGER DEFAULT 0, PRIMARY KEY(scope,k));
            CREATE TABLE IF NOT EXISTS pieces(
              scope TEXT, k TEXT, sender INTEGER, number INTEGER, value TEXT,
              PRIMARY KEY(scope,k,sender,number,value));
            CREATE TABLE IF NOT EXISTS sends(
              scope TEXT, k TEXT, action TEXT, status TEXT,
              PRIMARY KEY(scope,k,action));
        """)

    @classmethod
    async def configured(cls, client, bot, group, dry_run):
        members = os.getenv("RELAY_PEERS", "").strip()
        owner = os.getenv("RELAY_NAME", "").strip()
        if not members or not owner:
            print("Relay disabled: configure RELAY_PEERS and RELAY_NAME", flush=True)
            return None
        peers = {int(x.strip()) for x in members.split(",")}
        me = (await client.get_me()).id
        if (len(peers) != 2 or min(peers) <= 0 or me in peers or bot.id in peers
                or group >= 0 or not bot.bot or bot.username.lower() != "tdsiitmbot"):
            raise ValueError("Check relay identities")
        path = Path(os.getenv("RELAY_DB", "~/.tds-relay/relay.db")).expanduser()
        flag = os.getenv("RELAY_LIVE", "").strip().lower()
        live = not dry_run and flag in {"1", "true"}
        since = os.getenv("RELAY_SINCE", "").strip()
        # By default recover still-open questions after a restart. An explicit
        # cutoff remains a hard lower bound, even when recovering history.
        enabled_at = 0
        if live and since:
            if not re.fullmatch(r"[0-9]{1,10}", since) or not 0 < int(since) <= time.time():
                raise ValueError("RELAY_SINCE must be blank or a past Unix timestamp in seconds")
            enabled_at = int(since)
        relay = cls(client, bot.id, group, me, peers, owner, path, live)
        relay.enabled_at = enabled_at
        if not live:
            reason = "DRY_RUN must be false" if dry_run else "set RELAY_LIVE=1"
            print("Relay DRY RUN:", reason, flush=True)
        return relay

    def active(self):
        return self.db.execute(
            "SELECT * FROM rounds WHERE scope=? AND due>? AND opened>=? AND blocked=0",
            (self.scope, time.time() + 10, self.enabled_at)).fetchall()

    def observe(self, message):
        text = (message.raw_text or "").strip()
        if message.fwd_from:
            return
        if message.out:
            # A redeploy can lose the local SQLite file. Recover our own
            # previous group actions before trying to send them again.
            if message.chat_id == self.group and message.sender_id == self.me:
                for row in self.active():
                    key = row["k"]
                    if text.startswith(f"/answer@tdsiitmbot {key} "):
                        actions = ("share", "answer")
                    elif text == f"{key} Fragment {row['number']}: {row['value']}":
                        actions = ("share",)
                    else:
                        continue
                    with self.db:
                        self.db.executemany("INSERT OR REPLACE INTO sends VALUES(?,?,?,'sent')",
                                            [(self.scope, key, action) for action in actions])
            return
        if message.chat_id == self.bot and message.sender_id == self.bot:
            data = challenge(text, message.date, self.owner)
            if not data or data[3] <= time.time() + 10:
                return
            key, number, value, due = data
            with self.db:
                self.db.execute("""INSERT OR IGNORE INTO rounds
                    (scope,k,source,opened,number,value,due) VALUES(?,?,?,?,?,?,?)""",
                    (self.scope, key, message.id, message.date.timestamp(), number, value, due))
                self.db.execute("""UPDATE rounds SET blocked=1 WHERE scope=? AND k=?
                    AND (number<>? OR value<>? OR due<>?)""",
                    (self.scope, key, number, value, due))
            return
        if message.chat_id != self.group or message.sender_id not in self.peers:
            return
        part = peer_share(text)
        if not part:
            return
        rounds = self.active()
        for row in rounds:
            if part["key"]:
                if part["key"] != row["k"]:
                    continue
            elif len(rounds) != 1 or message.date.timestamp() < row["opened"]:
                # Untagged fragments are ambiguous before this account opened the round.
                continue
            if message.date.timestamp() >= row["due"]:
                continue
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO pieces VALUES(?,?,?,?,?)",
                                (self.scope, row["k"], message.sender_id,
                                 int(part["number"]), part["value"]))

    async def open_invitation(self, message):
        if (message.sender_id != self.bot or message.chat_id not in (self.bot, self.group)
                or message.out or message.fwd_from or message.date.timestamp() < self.enabled_at):
            return
        invite = invitation(message.raw_text or "", message.date)
        if not invite or invite[1] <= time.time() + 10:
            return
        key, due = invite
        if self.db.execute("SELECT 1 FROM rounds WHERE scope=? AND k=?",
                           (self.scope, key)).fetchone():
            return
        await self.send_once(key, "open", self.bot, f"/open {key}", due)

    async def send_once(self, key, action, destination, text, due, row=None):
        args = (self.scope, key, action)
        prior = self.db.execute(
            "SELECT status FROM sends WHERE scope=? AND k=? AND action=?", args
        ).fetchone()
        if prior:
            if prior[0] == "unknown":
                print("Relay delivery uncertain, check Telegram:", action, flush=True)
            return prior[0] == "sent"
        if not self.live:
            print("Relay dry run: would", action, flush=True)
            return True
        if row is not None:
            original = await self.client.get_messages(self.bot, ids=row["source"])
            expected = (key, row["number"], row["value"], due)
            if (not original or original.out or original.fwd_from
                    or original.chat_id != self.bot or original.sender_id != self.bot
                    or challenge(original.raw_text or "", original.date, self.owner) != expected):
                print("Relay stopped: question status changed", flush=True)
                return False
        if time.time() + 10 >= due:
            return False
        with self.db:
            count = self.db.execute(
                "INSERT OR IGNORE INTO sends VALUES(?,?,?,'unknown')", args).rowcount
        if not count:
            return False
        # On timeout or crash retain 'unknown' for manual reconciliation.
        await self.client.send_message(destination, text, parse_mode=None)
        with self.db:
            self.db.execute(
                "UPDATE sends SET status='sent' WHERE scope=? AND k=? AND action=?", args)
        print("Relay sent:", action, flush=True)
        return True

    async def advance(self):
        for row in self.active():
            key = row["k"]
            share = f"{key} Fragment {row['number']}: {row['value']}"
            if not await self.send_once(key, "share", self.group, share, row["due"], row):
                continue
            pieces = self.db.execute("SELECT * FROM pieces WHERE scope=? AND k=?",
                                     (self.scope, key)).fetchall()
            values = {row["number"]: row["value"]}
            values.update({p["number"]: p["value"] for p in pieces})
            if len(pieces) < 2 and len(values) == len(pieces) + 1:
                print("Relay waiting for fragments:", sorted({1, 2, 3} - values.keys()), flush=True)
                continue
            if (len(pieces) != 2 or {p["sender"] for p in pieces} != self.peers
                    or set(values) != {1, 2, 3}):
                print("Relay conflict: check fragment numbers and senders", flush=True)
                continue
            joined = "-".join(values[i] for i in (1, 2, 3))
            answer = f"/answer@tdsiitmbot {key} {joined}"
            await self.send_once(key, "answer", self.group, answer, row["due"], row)

    async def handle(self, message=None):
        async with self.lock:
            try:
                if message is None:
                    recent = [item async for item in self.client.iter_messages(self.bot, limit=30)]
                    for item in recent:
                        self.observe(item)
                    for item in recent:
                        await self.open_invitation(item)
                else:
                    self.observe(message)
                    await self.open_invitation(message)
                if message is None or (message.chat_id == self.bot and self.active()):
                    async for item in self.client.iter_messages(self.group, limit=100):
                        self.observe(item)
                        if message is None and item.sender_id == self.bot:
                            await self.open_invitation(item)
                await self.advance()
            except Exception as exc:
                print("Relay requires review:", type(exc).__name__, flush=True)
