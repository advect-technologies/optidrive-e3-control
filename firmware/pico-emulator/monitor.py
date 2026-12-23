"""CPython bench monitor. Leave this file on the host."""

import argparse
import asyncio

from optidrive_e3 import ModbusBus, OptidriveE3


async def monitor(args):
    async with ModbusBus(args.port, baudrate=args.baud) as bus:
        drive = OptidriveE3(bus, args.address)
        while True:
            print(await drive.read_status(), flush=True)
            await asyncio.sleep(0.5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    parser.add_argument("--address", type=int, default=1)
    parser.add_argument("--baud", type=int, default=115200)
    try:
        asyncio.run(monitor(parser.parse_args()))
    except KeyboardInterrupt:
        pass
