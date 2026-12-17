"""Read recent group senders locally. Run with python -m scripts.relay_peers."""
import asyncio
import os

from app.telegram_client import make_client


async def main():
    client = make_client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise SystemExit("Session expired")
        group_id = int(os.environ["TG_GROUP_ID"])
        if group_id >= 0:
            raise SystemExit("Check TG_GROUP_ID")
        async for dialog in client.iter_dialogs():
            if dialog.is_group and dialog.id == group_id:
                print("Configured group:", dialog.name)
                seen = set()
                async for message in client.iter_messages(dialog.entity, limit=100):
                    if message.out or message.sender_id in seen:
                        continue
                    seen.add(message.sender_id)
                    sender = await message.get_sender()
                    if sender and message.sender_id > 0 and not sender.bot:
                        print(sender.id, sender.first_name, sender.last_name or "",
                              sender.username or "")
                return
        raise SystemExit("Configured group was not found. Check TG_GROUP_ID.")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
