"""Count telemetry msgs/s and distinct robots seen on the broker (used by P2-04 / P5-03)."""

import argparse
import asyncio
import contextlib
import time

import aiomqtt


async def main(host: str, port: int, seconds: float) -> None:
    seen: set[str] = set()
    n = 0
    async with aiomqtt.Client(host, port) as c:
        await c.subscribe("fleet/+/telemetry", qos=0)
        t0 = time.time()

        async def loop() -> None:
            nonlocal n
            async for m in c.messages:
                n += 1
                seen.add(str(m.topic).split("/")[1])

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(loop(), seconds)
        dt = time.time() - t0
    print(f"msgs={n} rate={n / dt:.0f}/s robots_seen={len(seen)} window={dt:.1f}s")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=11883)
    p.add_argument("--seconds", type=float, default=10)
    a = p.parse_args()
    asyncio.run(main(a.host, a.port, a.seconds))
