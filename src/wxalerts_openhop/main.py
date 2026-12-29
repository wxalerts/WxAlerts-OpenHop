"""Console entry point."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from .app import App

log = logging.getLogger("wxalerts_openhop")

STOP_TIMEOUT = 2.0


async def serve(app: App) -> None:
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stop.set)
    running = asyncio.create_task(app.run(stop))
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait([running, stopping], return_when=asyncio.FIRST_COMPLETED)
    stopping.cancel()
    done, _ = await asyncio.wait([running], timeout=STOP_TIMEOUT)
    if not done:
        log.warning("Stop timed out")
        running.cancel()
        return
    running.result()


def main() -> None:
    data = os.environ.get("OPENHOP_PLUGIN_DATA")
    if not data:
        print("OPENHOP_PLUGIN_DATA is not set. It must name the data directory.", file=sys.stderr)
        sys.exit(2)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    log.info("Starting")
    asyncio.run(serve(App(Path(data), os.environ)))
    log.info("Stopped")


if __name__ == "__main__":
    main()
