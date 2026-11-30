import asyncio
import uuid

import aiomqtt
import asyncpg
import httpx

from .conftest import MQTT_HOST, MQTT_PORT, MQTT_PROXY_PORT, PG_DSN, TOXIPROXY_API


async def test_mqtt_roundtrip_through_toxiproxy() -> None:
    topic = f"test/{uuid.uuid4()}"
    async with aiomqtt.Client(MQTT_HOST, MQTT_PORT) as sub:
        await sub.subscribe(topic, qos=1)
        async with aiomqtt.Client(MQTT_HOST, MQTT_PROXY_PORT) as pub:
            await pub.publish(topic, b"hello", qos=1)
        msg = await asyncio.wait_for(anext(aiomqtt_messages(sub)), timeout=5)
        assert msg.payload == b"hello"


async def aiomqtt_messages(client: aiomqtt.Client):  # type: ignore[no-untyped-def]
    async for m in client.messages:
        yield m


async def test_toxiproxy_api_lists_mqtt_proxy() -> None:
    async with httpx.AsyncClient() as c:
        r = await c.get(f"{TOXIPROXY_API}/proxies")
    assert r.status_code == 200
    assert "mqtt" in r.json()


async def test_postgres_reachable() -> None:
    conn = await asyncpg.connect(PG_DSN)
    try:
        assert await conn.fetchval("select 1") == 1
    finally:
        await conn.close()
