import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI, Response
from app.telegram_client import listen

async def supervise(ready):
    delay = 5
    while True:
        try:
            await listen(ready)
        except Exception as error:
            print("Telegram listener failed:", type(error).__name__, flush=True)
        ready.clear()
        print("Restarting Telegram listener in", delay, "seconds", flush=True)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


@asynccontextmanager
async def lifespan(app):
    app.state.ready = asyncio.Event()
    app.state.worker = asyncio.create_task(supervise(app.state.ready))
    try:
        yield
    finally:
        app.state.worker.cancel()
        with suppress(asyncio.CancelledError):
            await app.state.worker

app = FastAPI(lifespan=lifespan)

@app.get('/')
@app.head('/')
async def health(response: Response):
    if app.state.worker.done() or not app.state.ready.is_set():
        response.status_code = 503
        return {'status': 'worker_unavailable'}
    return {'status': 'running'}
