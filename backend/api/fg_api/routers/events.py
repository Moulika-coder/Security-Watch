"""WebSocket feed of incident events for the dashboard."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session, sessionmaker

from fg_api.core.db import get_session_factory
from fg_api.core.security import ACCESS, decode_token_claims
from fg_api.models import User
from fg_api.services.realtime import hub

router = APIRouter(tags=["events"])

AUTH_TIMEOUT_S = 5.0
POLICY_VIOLATION = 1008


def _authenticate(token: object, factory: sessionmaker[Session]) -> bool:
    claims = decode_token_claims(token, ACCESS) if isinstance(token, str) else None
    if claims is None:
        return False
    with factory() as db:
        user = db.get(User, claims[0])
        return bool(user and user.is_active and user.token_version == claims[1])


@router.websocket("/ws/events")
async def events(
    websocket: WebSocket, factory: Annotated[sessionmaker, Depends(get_session_factory)]
):
    """Send `{"token": "<access token>"}` first (kept out of URLs and logs), then get events."""
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_S)
        authenticated = isinstance(first, dict) and _authenticate(first.get("token"), factory)
    except (TimeoutError, WebSocketDisconnect, ValueError):
        authenticated = False
    if not authenticated:
        await websocket.close(code=POLICY_VIOLATION)
        return

    queue = hub.subscribe()
    await websocket.send_json({"type": "ready"})

    async def pump() -> None:
        while True:
            await websocket.send_json(await queue.get())

    async def watch_disconnect() -> None:
        try:
            while True:
                await websocket.receive_text()  # client messages are ignored
        except WebSocketDisconnect:
            return

    tasks = [asyncio.create_task(pump()), asyncio.create_task(watch_disconnect())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        hub.unsubscribe(queue)
