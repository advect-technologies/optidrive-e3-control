"""Read one status snapshot without issuing commands."""

import argparse
import asyncio
from dataclasses import asdict

from optidrive_e3 import ModbusBus, OptidriveE3, SimulatedDrive

from .config import load_config


async def snapshot(path):
    config = load_config(path)
    if config.drive.mode == "simulation":
        return await SimulatedDrive().read_status()
    async with ModbusBus(**asdict(config.serial)) as bus:
        return await OptidriveE3(bus, config.drive.address).read_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    print(asyncio.run(snapshot(parser.parse_args().config)))
