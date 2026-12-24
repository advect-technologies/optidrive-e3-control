import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer
from blower_control.config import load_config
from blower_control.controller import BlowerController
from blower_control.events import Journal
from blower_control.server import create_app


@pytest.fixture
async def client():
    config = load_config("config/app.example.toml")
    assert config.recording.sample_hz == 1 and config.web.update_hz == 5
    async with TestClient(TestServer(create_app(BlowerController(config)))) as http:
        yield http


def test_overflow():
    journal = Journal(2)
    cursor = journal.entries[0]["id"]
    journal.add("state", "one")
    assert len(journal.since(cursor)[1]) == 1
    journal.add("state", "two")
    reset, entries = journal.since(cursor)
    assert reset and len(entries) == 2


async def read_event(response, kind):
    async with asyncio.timeout(2):
        while True:
            raw = await response.content.readuntil(b"\n\n")
            if not raw:
                raise ValueError("Stream closed")
            if f"event: {kind}\n".encode() in raw:
                return json.loads(raw.split(b"data: ")[1])


async def test_shared_stream(client):
    base = "/api/v1/"
    a = await client.get(base + "stream")
    b = await client.get(base + "stream")
    state = await read_event(a, "snapshot")
    assert state["phase"] == "stopped"
    await read_event(b, "snapshot")
    body = {"hz": 20, "revision": state["revision"]}
    response = await client.post(
        base + "control/frequency", json=body, headers={"X-Session": "Tab-1"}
    )
    assert response.status == 200
    first = await read_event(a, "log")
    assert first == await read_event(b, "log") and first["source"] == "Tab-1"
    a.close()
    b.close()
    replay = await client.get(base + "stream", headers={"Last-Event-ID": first["id"]})
    assert (await read_event(replay, "log"))["kind"] == "state"
    replay.close()
    assert (await client.post(base + "control/start", json=body)).status == 409
    updated = await response.json()
    started = await client.post(
        base + "control/start", json={"revision": updated["revision"]}
    )
    assert (await started.json())["phase"] == "running"
    assert (await client.post(base + "control/stop", json={})).status == 200
    assert (await client.get(base + "health")).status == 200


@pytest.mark.parametrize("path", ["/", "/app.js", "/styles.css"])
async def test_dashboard_assets(client, path):
    response = await client.get(path)
    assert response.status == 200
    assert await response.read()


async def test_validation(client):
    path = "/api/v1/control/frequency"
    assert (
        await client.post(path, json={}, headers={"Origin": "https://other.invalid"})
    ).status == 403
    assert (await client.post(path, data="test")).status == 415
    assert (await client.post(path, json={"hz": True})).status == 400
    state = await (await client.get("/api/v1/state")).json()
    assert (
        await client.post(path, json={"hz": 999, "revision": state["revision"]})
    ).status == 409
