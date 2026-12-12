import os
from dotenv import load_dotenv
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

load_dotenv()
with TelegramClient(StringSession(os.environ['TG_SESSION_STRING']),
                    int(os.environ['TG_API_ID']), os.environ['TG_API_HASH']) as client:
    for dialog in client.iter_dialogs():
        if dialog.is_group:
            print(dialog.id, dialog.name)