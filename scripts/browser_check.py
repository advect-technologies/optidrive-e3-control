"""Optional smoke test using a local Edge installation and a simulated drive."""

import asyncio
import os

from aiohttp import web
from blower_control.config import load_config
from blower_control.controller import BlowerController
from blower_control.server import create_app
from optidrive_e3 import SimulatedDrive
from playwright.async_api import async_playwright, expect


async def main():
    drive = SimulatedDrive()
    controller = BlowerController(load_config("config/app.example.toml"), drive=drive)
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


asyncio.run(main())
