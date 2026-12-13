
import os
import asyncio
import time
import re

from collections import deque
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.sessions import StringSession

from app.agent import solve

load_dotenv()


IGNORE_MESSAGES = [
    "open a question from games",
    "incorrect answer",
    "wrong answer",
    "correct answer",
    "answer accepted",
    "already submitted",
    "time expired",
    "no active question",
    "try again later",
    "test passed",
    "test successful"
]


def is_agent_task(text):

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

    # Ignore questions intended for humans
    return False


def make_client():
    return TelegramClient(
        StringSession(os.environ["TG_SESSION_STRING"]),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
        auto_reconnect=True
    )


async def listen():

    client = make_client()
    await client.connect()

    lock = asyncio.Lock()
    processed = set()
    submissions = deque()

    dry_run = (
        os.getenv("DRY_RUN", "true").lower() == "true"
    )

    try:

        if not await client.is_user_authorized():
            raise RuntimeError("Telegram session expired")

        bot = await client.get_entity(
            os.getenv("TG_BOT", "tdsiitmbot")
        )

        group_id = int(os.environ["TG_GROUP_ID"])

        @client.on(events.NewMessage(
            chats=[bot.id, group_id],
            incoming=True
        ))
        async def handler(event):

            task = event.raw_text or ""

            if not task.strip():
                return

            is_bot = (
                event.chat_id == bot.id
                and event.sender_id == bot.id
            )

            is_group = (
                event.chat_id == group_id
                and event.mentioned
            )

            if not is_bot and not is_group:
                return

            # Ignore bot feedback and status messages
            if is_bot and any(
                task.lower().strip().startswith(phrase)
                for phrase in IGNORE_MESSAGES
            ):
                print(
                    "Ignoring bot feedback",
                    flush=True
                )
                return

            # IMPORTANT: Filter human-only questions
            if is_bot and not is_agent_task(task):
                print(
                    "Ignored: Not an AI agent task",
                    flush=True
                )
                return

            async with lock:

                key = (event.chat_id, event.id)

                if key in processed:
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
                    print(
                        "Rate limit: ignoring message",
                        flush=True
                    )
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

                    print(
                        "AI Answer:", answer,
                        flush=True
                    )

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
            "AI Telegram agent v3 is running!",
            flush=True
        )

        print(
            "Agent-only task filtering enabled!",
            flush=True
        )

        await client.run_until_disconnected()

    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(listen())
