"""API + dashboard service (ARCHITECTURE §7.7). Routers are added by later tasks (tasks, operator commands)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fleet.api.hub import SnapshotHub
from fleet.config import Settings, get_settings
from fleet.domain.grid import generate
from fleet.observability.logging import configure_logging
from fleet.observability.metrics import start_metrics_server

STATIC = Path(__file__).parent / "static"


def create_app(s: Settings, hub: SnapshotHub | None = None, start_hub: bool = True) -> FastAPI:
    hub = hub or SnapshotHub(f"http://127.0.0.1:{s.fleet_state_http_port}")
    wh = generate(s.map_width, s.map_height)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start_hub:
            hub.start()
        yield
        await hub.stop()

    app = FastAPI(title="fleet-api", lifespan=lifespan)
    app.state.hub, app.state.settings = hub, s

    @app.get("/api/map")
    def get_map() -> dict[str, Any]:
        return wh.to_dict()

    @app.get("/api/snapshot")
    def get_snapshot() -> dict[str, Any]:
        return hub.latest

    @app.websocket("/ws/snapshot")
    async def ws_snapshot(ws: WebSocket) -> None:
        await ws.accept()
        version = 0
        try:
            while True:
                version, snap = await hub.wait_newer(version)
                await ws.send_json(snap)
        except WebSocketDisconnect:
            return

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    s = get_settings()
    configure_logging("api", s.log_level, s.log_json)
    start_metrics_server(s.metrics_port_base + 2)
    uvicorn.run(create_app(s), host="0.0.0.0", port=s.api_port, log_level="warning")
