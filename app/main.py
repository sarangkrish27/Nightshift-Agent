import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI, Response
from app.telegram_client import listen

@asynccontextmanager
async def lifespan(app):
    app.state.worker = asyncio.create_task(listen())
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
    # Initial liveness only. Add real readiness before overnight use.
    if app.state.worker.done():
        response.status_code = 503
        return {'status': 'worker_stopped'}
    return {'status': 'running'}