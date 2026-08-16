from __future__ import annotations

import httpx

from shared.config import get_bot_token


async def send_message(chat_id: str, text: str, parse_mode: str | None = None) -> None:
    url = f"https://api.telegram.org/bot{get_bot_token()}/sendMessage"
    payload: dict = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
