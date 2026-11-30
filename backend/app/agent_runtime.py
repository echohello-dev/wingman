"""Client for the single-owner Pi Durable service."""
import time
from uuid import uuid4

import httpx

from app.config import settings


def _post(path: str, payload: dict) -> dict:
    with httpx.Client(
        base_url=settings.PI_RUNTIME_URL,
        headers={"Authorization": f"Bearer {settings.PI_RUNTIME_TOKEN}"},
        timeout=30,
    ) as client:
        # Both write routes deduplicate retries after an ambiguous network failure.
        for attempt in range(3):
            try:
                response = client.post(path, json=payload)
                response.raise_for_status()
                return response.json()
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(0.25 * (attempt + 1))


def submit(payload: dict) -> dict:
    return _post("/jobs", payload)


def record_slack_feedback(channel: str, message_ts: str, user_id: str, reaction: str) -> None:
    _post("/slack-feedback", {
        "channel": channel,
        "message_ts": message_ts,
        "user_id": user_id,
        "reaction": reaction,
    })


def generate(payload: dict) -> dict:
    job = submit(payload)
    deadline = time.monotonic() + settings.PI_WAIT_TIMEOUT_SECONDS
    with httpx.Client(
        base_url=settings.PI_RUNTIME_URL,
        headers={"Authorization": f"Bearer {settings.PI_RUNTIME_TOKEN}"},
        timeout=30,
    ) as client:
        while time.monotonic() < deadline:
            response = client.get(f"/jobs/{job['id']}")
            response.raise_for_status()
            state = response.json()
            if state["status"] == "done":
                return state["result"]
            if state["status"] in ("failed", "delivery_failed"):
                raise RuntimeError(state["error"] or "Pi job failed")
            time.sleep(0.25)
    raise TimeoutError(f"Pi job {job['id']} is still running; retry with the same request ID")


def request_id() -> str:
    return str(uuid4())
