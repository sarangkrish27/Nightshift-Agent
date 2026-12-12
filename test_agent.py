import asyncio
from dotenv import load_dotenv
from app.agent import solve

load_dotenv()


async def main():
    answer = await solve("What is 25 multiplied by 32?")
    print(answer)


asyncio.run(main())