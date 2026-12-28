import asyncio
import json
import re
import socket
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import web

from .controller import BlowerController, CommandError

STATIC = Path(__file__).with_name("static")


def snapshot(c):
    state = c.state.latest
    age = (
        (datetime.now(UTC) - state.measured_at).total_seconds()
        if state.measured_at
        else None
    )
    return {
        **asdict(state),
        "measured_at": state.measured_at.isoformat() if state.measured_at else None,
        "age": age,
        "recording": c.recorder.health(),
        "stale": state.stale,
        "revision": f"{c.events.epoch}:{c.events.revision}",
    }


def packet(kind, data):
    prefix = f"id: {data['id']}\n" if kind == "log" else ""
    return f"{prefix}event: {kind}\ndata: {json.dumps(data)}\n\n".encode()


async def stream(request, c):
    response = web.StreamResponse(
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        }
    )
    await response.prepare(request)
    cursor = request.headers.get("Last-Event-ID")
    loop = asyncio.get_running_loop()
    due = 0
    try:
        while True:
            changed = c.events.changed
            reset, items = c.events.since(cursor)
            buf = bytearray()
            if reset:
                buf.extend(packet("history_reset", {}))
            for item in items:
                buf.extend(packet("log", item))
                cursor = item["id"]
            if loop.time() >= due:
                buf.extend(packet("snapshot", snapshot(c)))
                due = loop.time() + 1 / c.config.web.update_hz
            if buf:
                async with asyncio.timeout(10):
                    await response.write(bytes(buf))
            try:
                async with asyncio.timeout_at(due):
                    await changed.wait()
            except TimeoutError:
                pass
    except (ConnectionError, TimeoutError):
        return response


async def command(request, c):
    action = request.match_info["action"]
    if request.headers.get(
        "Origin", f"{request.scheme}://{request.host}"
    ) != f"{request.scheme}://{request.host}" or request.headers.get(
        "Sec-Fetch-Site", "same-origin"
    ) not in ("same-origin", "none"):
        raise web.HTTPForbidden()
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        body = await request.json()
    except ValueError as exc:
        raise web.HTTPBadRequest() from exc
    if not isinstance(body, dict):
        raise web.HTTPBadRequest()
    source = request.headers.get("X-Session", "API")
    if not re.fullmatch("[a-zA-Z0-9-]{1,18}", source):
        raise web.HTTPBadRequest()
    hz = body.get("hz")
    if action == "frequency" and type(hz) not in (int, float):
        raise web.HTTPBadRequest()
    label = action.capitalize() + (f" {hz} Hz" if action == "frequency" else "")
    c.events.add("command", label + " requested", source)
    try:
        if action != "stop" and body.get("revision") != snapshot(c)["revision"]:
            raise CommandError("State changed. Review the current settings.")
        if action == "frequency":
            result = await c.set_frequency(hz)
            outcome = "staged" if result.phase == "stopped" else "applied"
        else:
            await {"start": c.start, "stop": c.stop, "reset": c.reset_fault}[action]()
            outcome = "acknowledged"
    except CommandError as exc:
        c.events.add("warning", f"{label} · {exc}", source)
        return web.json_response({"error": str(exc)}, status=409)
    c.events.add("write", f"{label} {outcome}", source)
    return web.json_response(snapshot(c))


def create_app(c: BlowerController):
    app = web.Application(client_max_size=2048)

    async def lifecycle(app):
        async with c.running():
            yield

    app.cleanup_ctx.append(lifecycle)

    async def read(request):
        name = request.match_info["name"]
        if name == "stream":
            return await stream(request, c)
        if name == "events":
            return web.json_response(list(c.events.entries))
        if name == "config":
            return web.json_response(
                dict(
                    mode=c.config.drive.mode,
                    hostname=socket.gethostname(),
                    address=c.config.drive.address,
                    poll_hz=c.config.drive.poll_hz,
                    update_hz=c.config.web.update_hz,
                    history=c.config.web.history,
                    **asdict(c.config.control),
                )
            )
        if name == "health":
            ok = not c.state.latest.stale
            return web.json_response(
                {"online": ok, "recording": c.recorder.health()},
                status=200 if ok else 503,
            )
        return web.json_response(snapshot(c))

    async def post(request):
        return await command(request, c)

    async def asset(request):
        return web.FileResponse(
            STATIC / request.match_info.get("file", "index.html"),
            headers={"Cache-Control": "no-cache"},
        )

    app.router.add_get("/api/v1/{name:state|events|config|stream|health}", read)
    app.router.add_post("/api/v1/control/{action:start|stop|reset|frequency}", post)
    app.router.add_get("/", asset)
    app.router.add_get("/{file:app[.]js|styles[.]css}", asset)
    return app
