"""Read one status snapshot or watch the blower without issuing commands."""

import argparse
import asyncio
from dataclasses import asdict

from optidrive_e3 import ModbusBus, OptidriveE3, SimulatedDrive

from .config import load_config
from .controller import BlowerController


async def watch(path):
    controller = BlowerController(load_config(path))
    async with controller.running():
        with controller.state.subscribe() as updates:
            while True:
                state = await updates.get()
                print(state, flush=True)
                updates.task_done()


async def snapshot(path):
    config = load_config(path)
    if config.drive.mode == "simulation":
        return await SimulatedDrive().read_status()
    async with ModbusBus(**asdict(config.serial)) as bus:
        return await OptidriveE3(bus, config.drive.address).read_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Poll continuously and reconnect after errors",
    )
    args = parser.parse_args()
    try:
        if args.watch:
            asyncio.run(watch(args.config))
        else:
            print(asyncio.run(snapshot(args.config)))
    except KeyboardInterrupt:
        pass
