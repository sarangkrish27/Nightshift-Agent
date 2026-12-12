import os
from dotenv import load_dotenv
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

load_dotenv()
with TelegramClient(StringSession(), int(os.environ['TG_API_ID']),
                    os.environ['TG_API_HASH']) as client:
    # Telethon prompts for phone, login code and 2FA locally if needed.
    print(client.session.save())