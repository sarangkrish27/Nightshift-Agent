
import os
import asyncio
import time
import re

from collections import deque
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.sessions import StringSession

from app.agent import solve
from app.relay import Relay, challenge, invitation, relay_text
from app.routing import Inbox

load_dotenv()


def uses_original_solver(text):

    text = text.strip()
    lower = text.lower()

    # Allow official /test_agent practice questions
    if (
        lower.startswith("agent test")
        and "/test_agent HASH" in text
    ):
        return True

    # Allow overnight agent questions
    if (
        lower.startswith("agent, are you awake?")
        and re.search(
            r"(?m)^/answer awake-[a-zA-Z0-9]+\s+",
            text
        )
    ):
        return True

    # Other formats go through the course inbox.
    return False


def make_client():
    return TelegramClient(
        StringSession(os.environ["TG_SESSION_STRING"]),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
        auto_reconnect=True
    )


async def listen(ready=None):

    recovery = []
    client = make_client()
    inbox = relay = None

    lock = asyncio.Lock()
    processed = set()
    submissions = deque()

    dry_run = (
        os.getenv("DRY_RUN", "true").strip().lower() != "false"
    )

    try:

        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Telegram session expired")

        bot = await client.get_entity(
            os.getenv("TG_BOT", "tdsiitmbot")
        )

        group_id = int(os.environ["TG_GROUP_ID"])

        if not bot.bot or (bot.username or "").lower() != "tdsiitmbot":
            raise RuntimeError("Check configured course bot identity")
        inbox = Inbox.configured(dry_run)
        try:
            relay = await Relay.configured(client, bot, group_id, dry_run)
        except ValueError as exc:
            print("Relay disabled: check RELAY_PEERS, identities and RELAY_SINCE",
                  type(exc).__name__, flush=True)
            relay = None

        if relay:
            # StringSession does not persist the access hash for a supergroup.
            try:
                await client.get_input_entity(group_id)
            except ValueError:
                async for dialog in client.iter_dialogs():
                    if dialog.is_group and dialog.id == group_id:
                        break
                else:
                    print("Relay disabled: TG_GROUP_ID missing from dialogs", flush=True)
                    relay = None

        inbox.relay = relay
        adaptive = os.getenv("ADAPTIVE_CLASSIFY") == "1"
        print("Adaptive inbox:", ("LIVE" if inbox.live else "dry run") if adaptive else "disabled",
              flush=True)

        def reserved(text):
            return bool(re.search(r"\bagent relay\b|\brelay-[a-z0-9]+", text, re.I))

        @client.on(events.MessageEdited(chats=[bot.id, group_id], incoming=True))
        async def edited(event):
            if reserved(event.raw_text or "") or (event.chat_id == group_id and relay_text(event.raw_text or "")):
                await handler(event)
            elif event.chat_id == bot.id and event.sender_id == bot.id:
                inbox.record(event, "review: course message edited")

        @client.on(events.NewMessage(
            chats=[bot.id, group_id],
            incoming=True
        ))
        async def handler(event, recovering=False):

            task = event.raw_text or ""

            is_bot = (
                event.chat_id == bot.id
                and event.sender_id == bot.id
            )

            # Fragment coordination is independent of mentions and the AI solver.
            if is_bot and inbox.feedback(event.message):
                return
            if reserved(task) or (not is_bot and relay_text(task)):
                if is_bot and (not relay or not (
                    challenge(task, event.message.date, relay.owner)
                    or invitation(task, event.message.date)
                )):
                    inbox.record(event, "review: relay disabled or needs opening/status check")
                elif relay and (event.sender_id == bot.id or event.sender_id in relay.peers):
                    await relay.handle(event.message)
                return

            is_group = (
                event.chat_id == group_id
                and event.mentioned
            )

            if not is_bot and not is_group:
                return

            if not is_bot and not task.strip():
                return

            async with lock:

                key = (event.chat_id, event.id)

                if key in processed and not recovering:
                    return

                processed.add(key)

                # Rate limiting
                now = time.monotonic()

                while (
                    submissions
                    and now - submissions[0] > 60
                ):
                    submissions.popleft()

                if len(submissions) >= 3:
                    if recovering:
                        return
                    if is_bot:
                        inbox.record(event, "review: submission rate limit")
                    print(
                        "Rate limit: ignoring message",
                        flush=True
                    )
                    return

                if is_bot and not uses_original_solver(task):
                    if await inbox.route(event, client):
                        submissions.append(time.monotonic())
                    return

                try:

                    print(
                        "AI agent task detected!",
                        flush=True
                    )

                    print(
                        "AI is solving the task...",
                        flush=True
                    )

                    answer = await asyncio.wait_for(
                        solve(task),
                        timeout=240
                    )

                    if not answer:
                        print(
                            "No reply needed",
                            flush=True
                        )
                        return

                    answer = answer.strip()

                    if not answer or answer == "NO_REPLY":
                        return

                    if len(answer) > 4096:
                        print(
                            "Answer too long",
                            flush=True
                        )
                        return

                    if dry_run:
                        print(
                            "Dry run enabled",
                            flush=True
                        )
                        return

                    # Submit the practice test normally
                    if (
                        is_bot
                        and task.strip().lower().startswith(
                            "agent test"
                        )
                    ):
                        await client.send_message(
                            bot,
                            answer,
                            parse_mode=None
                        )

                    # Reply directly to overnight tasks
                    # and P2 group mentions
                    else:
                        await event.reply(
                            answer,
                            parse_mode=None
                        )

                    submissions.append(time.monotonic())

                    print(
                        "Answer submitted successfully",
                        flush=True
                    )

                except Exception as e:
                    print(
                        "Agent error:",
                        type(e).__name__,
                        flush=True
                    )

        print(
            "Telegram agent with course inbox is running!",
            flush=True
        )

        if relay:
            if relay.live:
                print("Relay LIVE: sharing and answering enabled", flush=True)

            async def recover():
                while True:
                    await relay.handle()
                    await asyncio.sleep(120)

            recovery.append(asyncio.create_task(recover()))

        if adaptive:
            async def recover_inbox():
                while True:
                    try:
                        await inbox.recover(client, bot.id,
                                            lambda t: reserved(t) or uses_original_solver(t), handler)
                    except Exception as error:
                        print("Course recovery failed:", type(error).__name__, flush=True)
                    await asyncio.sleep(60)

            recovery.append(asyncio.create_task(recover_inbox()))
        if ready:
            ready.set()
        await client.run_until_disconnected()

    finally:
        if ready:
            ready.clear()
        if recovery:
            for job in recovery:
                job.cancel()
            await asyncio.gather(*recovery, return_exceptions=True)
        await client.disconnect()
        if inbox:
            inbox.db.close()
        if relay:
            relay.db.close()


if __name__ == "__main__":
    asyncio.run(listen())
