"""Optional smoke test using a local Edge installation and a simulated drive."""

import asyncio
import json
import os
import socket
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web
from blower_control.config import load_config
from blower_control.controller import BlowerController
from blower_control.server import create_app
from optidrive_e3 import SimulatedDrive
from playwright.async_api import async_playwright, expect


async def main(directory):
    drive = SimulatedDrive()
    config = load_config("config/app.example.toml")
    controller = BlowerController(
        replace(
            config,
            recording=replace(
                config.recording,
                enabled=True,
                daq_config=str(directory / "daq.toml"),
                batch_s=1,
            ),
        ),
        drive=drive,
    )
    runner = web.AppRunner(create_app(controller), shutdown_timeout=1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    errors = []
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(channel="msedge", headless=True)
            a = await browser.new_page(viewport={"width": 1400, "height": 960})
            b = await browser.new_page(
                viewport={"width": 390, "height": 850}, device_scale_factor=1
            )
            for page in [a, b]:
                page.on("pageerror", lambda err: errors.append(str(err)))
                await page.goto("http://127.0.0.1:" + str(runner.addresses[0][1]))
                await expect(page.locator("#phase")).to_have_text("stopped")
                await expect(page.locator("h1")).to_have_text("Blower Control")
                await expect(page.locator("#hostname")).to_have_text(
                    socket.gethostname()
                )
                await expect(page.locator("#hostname")).to_be_visible()
                await expect(page).to_have_title(
                    f"Blower Control · {socket.gethostname()}"
                )
                await expect(page.locator("#serial")).to_have_text("S/N 57874501001")
                await expect(page.locator("#recording")).to_have_text("Recording 1 Hz")
                assert await page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
            await a.fill("#input", "55")
            await expect(a.locator("#apply")).to_be_disabled()
            await b.fill("#input", "30")
            await a.fill("#input", "22.5")
            await a.click("#apply")
            await expect(b.locator("#notice")).to_contain_text("changed")
            await expect(b.locator("#input")).to_have_value("30")
            await b.press("#input", "Escape")
            await a.click("#start")
            await expect(b.locator("#phase")).to_have_text("running")
            await expect(b.locator("#hz")).to_have_text("22.5")
            if os.getenv("SAVE_PREVIEWS"):
                await a.screenshot(path="desktop-check.png")
                await b.screenshot(path="mobile-check.png", full_page=True)
            before = await a.locator(".controls").bounding_box()
            await a.click("#pause")
            for i in range(100):
                controller.events.add("system", f"Simulated event {i}")
            await expect(b.locator("li").first).to_contain_text("event 99")
            await a.click("#pause")
            await expect(a.locator("li").first).to_contain_text("event 99")
            assert before == await a.locator(".controls").bounding_box()
            await a.click('[data-kind="commands"]')
            await expect(a.locator("li").first).to_contain_text("acknowledged")
            await a.click('[data-kind="all"]')
            await b.click("#stop")
            await expect(a.locator("#phase")).to_have_text("stopped")
            drive.inject_fault(12)
            await expect(a.locator("#alarm")).to_contain_text("12")
            await a.click("#reset")
            await expect(b.locator("#phase")).to_have_text("stopped")
            await a.click("#clear")
            assert await b.locator("li").count() > 5
            drive.set_connected(False)
            await expect(a.locator("#phase")).to_have_text("offline")
            drive.set_connected(True)
            await expect(a.locator("#phase")).to_have_text("stopped")
            await browser.close()
    finally:
        print(errors)
        await runner.cleanup()
    assert not errors


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    template = Path("config/daq.example.toml").read_text()
    (root / "daq.toml").write_text(template.replace("blower-data", root.as_posix()))
    asyncio.run(main(root))
    rows = [
        json.loads(line)
        for path in (root / "output").glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert rows and all(
        set(r["fields"]) == {"frequency_hz", "current_a", "torque_pct"} for r in rows
    )
